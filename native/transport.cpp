// A transport queue, not an inference queue. Only Blood assigns model lanes.
#include "bridge.hpp"
#include "counters.hpp"
#include "accepted.hpp"
#include <vector>
#include <charconv>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <csignal>
#include <deque>
#include <iostream>
#include <memory>
#include <sys/stat.h>
#include <sstream>
#include <thread>
#include <unordered_map>
namespace {
using Clock=std::chrono::steady_clock;
constexpr size_t max_body=1024*1024;
constexpr size_t max_output=2*1024*1024;
std::mutex activity_mu;
std::condition_variable activity;
u64 epoch=0;
static_assert(std::atomic<bool>::is_always_lock_free);
std::atomic<bool> stopping{false};
void stop_handler(int) { stopping=1; }

struct Request {
    u64 id=0,started=cv_now(),endpoint=0;
    std::string body;
    std::mutex mu;
    std::condition_variable cv;
    std::deque<std::string> chunks;
    size_t queued=0;
    int status=0;
    bool done=false,stream=false,closed=false;
};
using Ptr=std::shared_ptr<Request>;
std::mutex inbox_mu;
std::deque<Ptr> inbox;
std::unordered_map<u64,Ptr> open_requests;
u64 serial=0;
std::unique_ptr<ConvoyHttp> web;
std::vector<int> connections;
std::vector<std::thread> workers;
std::atomic<int> live{0};
std::thread server;
std::string unix_path;
struct stat bound_socket{};
bool offline=false;

void disconnected(Ptr p) {
    lock guard(p->mu);
    p->closed=true;
    p->cv.notify_all();
    cv_notify();
}

void accept_http(const httplib::Request & req,httplib::Response & res,u64 endpoint) {
    auto p=std::make_shared<Request>();
    p->endpoint=endpoint;
    p->body=req.body;
    {
        lock guard(inbox_mu);
        if (inbox.size()>=32 || stopping) {
            res.status=503;
            res.set_content(R"({"error":"queue full"})","application/json");
            return;
        }
        p->id=++serial;
        inbox.push_back(p);
        cv_notify();
    }
    lock guard(p->mu);
    while (!p->status && !p->closed && !stopping) {
        p->cv.wait_for(guard,std::chrono::milliseconds(100));
        if (req.is_connection_closed()) p->closed=true;
    }
    if (p->closed || !p->status) {
        res.status=503;
        res.set_content(R"({"error":"request cancelled"})","application/json");
        return;
    }
    res.status=p->status;
    res.set_header("Cache-Control","no-store");
    if (!p->stream) {
        res.set_content(std::move(p->chunks.front()),"application/json");
        return;
    }
    res.set_chunked_content_provider("application/x-ndjson",
        [p](size_t,httplib::DataSink & sink) {
            lock g(p->mu);
            while(p->chunks.empty() && !p->closed && !p->done && !stopping) {
                p->cv.wait_for(g,std::chrono::milliseconds(100));
                if (!sink.is_writable()) p->closed=true;
            }
            if (p->closed || stopping) return false;
            if (p->chunks.empty()) { g.unlock(); sink.done(); return true; }
            auto chunk=std::move(p->chunks.front());
            p->chunks.pop_front();
            p->queued-=chunk.size();
            g.unlock();
            return sink.write(chunk.data(),chunk.size());
        }, [p](bool){disconnected(p);});
}

bool copy_to(byte * dest,size_t len,const std::string & s) {
    if(s.size()>len) return false;
    std::memcpy(dest,s.data(),s.size());
    return true;
}
} // namespace

extern "C" u64 cv_now() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        Clock::now().time_since_epoch()).count();
}
void cv_notify() {
    lock g(activity_mu);
    ++epoch;
    activity.notify_one();
}
extern "C" u64 cv_epoch() {
    lock g(activity_mu);
    return epoch;
}
extern "C" void cv_wait(u64 before,u64 micros) {
    lock g(activity_mu);
    activity.wait_for(g,std::chrono::microseconds(micros),[before]{return epoch!=before;});
}
extern "C" u64 cv_stopping() { return stopping?1:0; }
extern "C" u64 cv_stamp(byte * buf,size_t len) {
    time_t t=std::time(nullptr);
    std::tm date{};
    gmtime_r(&t,&date);
    return std::strftime(reinterpret_cast<char*>(buf),len,"%Y-%m-%dT%H:%M:%SZ",&date);
}
extern "C" u64 cv_peak() { return std::max<int64_t>(0,counters::peak(0)); }
extern "C" int64_t cv_disk() { return counters::disk(0); }
extern "C" int64_t cv_device(u64 ops) { return counters::device(ops!=0); }

extern "C" int cv_listen(u64 port,const byte * path,size_t length,u64 engine) {
    std::signal(SIGPIPE,SIG_IGN);
    std::signal(SIGINT,stop_handler);
    std::signal(SIGTERM,stop_handler);
    offline=engine!=0;
    if (offline) {
        // Bound the line while reading, including malformed records without
        // a delimiter. The combined inbox limit protects the offline process.
        std::unique_ptr<char[]> line(new char[max_body+2]);
        size_t total=0;
        while(std::cin.getline(line.get(),max_body+2)) {
            const size_t n=size_t(std::cin.gcount())-(std::cin.eof()?0:1);
            if(!n) continue;
            if(n>max_body || inbox.size()>=1024 || total+n>32*max_body) return -1;
            total+=n;
            auto p=std::make_shared<Request>();
            p->id=++serial;
            p->endpoint=1;
            p->body.assign(line.get(),n);
            inbox.push_back(p);
        }
        return std::cin.bad() || !std::cin.eof() || inbox.empty() ? -1 : 0;
    }
    web=std::make_unique<ConvoyHttp>();
    web->new_task_queue=[](){return new httplib::ThreadPool(4,52,32);};
    web->set_payload_max_length(max_body);
    web->set_read_timeout(15,0);
    web->set_write_timeout(10,0);
    web->set_keep_alive_timeout(5);
    web->Get("/",[](auto &,auto & r){r.set_content("Ollama is running","text/plain");});
    web->Get("/api/version",[](auto &,auto & r){r.set_content(R"({"version":"0.1.0-convoy"})","application/json");});
    auto forward=[](u64 code){return [code](const httplib::Request & q,httplib::Response & r){
        accept_http(q,r,code);
    };};
    web->Post("/api/generate",forward(1));
    web->Post("/api/chat",forward(2));
    web->Get("/api/tags",forward(3));
    web->Get("/api/ps",forward(6));
    web->Post("/api/show",forward(4));
    web->Get("/metrics",forward(5));
    web->set_error_handler([](const httplib::Request &,httplib::Response & r){
        if (r.body.empty()) r.set_content(R"({"error":"unsupported endpoint or invalid HTTP request"})","application/json");
    });
    std::string host="127.0.0.1";
    if (length) {
        host.assign(reinterpret_cast<const char*>(path),length);
        if (host.rfind("fd:",0)==0) {
            std::istringstream args(host.substr(3));
            std::string arg;
            while (std::getline(args,arg,',')) {
                int fd = -1;
                auto [end,ec]=std::from_chars(arg.data(),arg.data()+arg.size(),fd);
                sockaddr_storage peer{};
                socklen_t size=sizeof(peer);
                if (ec!=std::errc() || end!=arg.data()+arg.size() || fd<3 ||
                    connections.size()>=48 || getpeername(fd,reinterpret_cast<sockaddr*>(&peer),&size) ||
                    peer.ss_family!=AF_UNIX ||
                    std::find(connections.begin(),connections.end(),fd)!=connections.end()) return -1;
                connections.push_back(fd);
            }
            if (connections.empty() || !web->adopt(connections.front())) return -1;
            live=int(connections.size());
            for (int fd:connections) workers.emplace_back([fd]{
                web->serve_connection(fd);
                if (--live==0) { stopping=1; cv_notify(); }
            });
            return 0;
        }
        struct stat st{};
        if (host.size()>100 || host.find('\0')!=std::string::npos ||
            lstat(host.c_str(),&st)==0 || errno!=ENOENT) return -1;
        web->set_address_family(AF_UNIX);
    }
    if (!web->bind_to_port(host,int(port))) return -1;
    if (length) {
        if (lstat(host.c_str(),&bound_socket) || !S_ISSOCK(bound_socket.st_mode)) return -1;
        unix_path=host;
        if(chmod(host.c_str(),0600)) return -1;
    }
    server=std::thread([]{web->listen_after_bind(); stopping=1;cv_notify();});
    return 0;
}
extern "C" int64_t cv_take(byte * dst,size_t len,u64 * meta,size_t nmeta) {
    lock g(inbox_mu);
    if (inbox.empty()) return offline?-1:0;
    auto p=inbox.front();
    inbox.pop_front();
    if (nmeta<3 || !copy_to(dst,len,p->body)) return -2;
    open_requests.emplace(p->id,p);
    meta[0]=p->endpoint;
    meta[1]=p->body.size();
    meta[2]=offline?cv_now():p->started;
    return int64_t(p->id);
}
extern "C" u64 cv_connected(u64 id) {
    auto it=open_requests.find(id);
    if (it==open_requests.end()) return 0;
    lock g(it->second->mu);
    return !it->second->closed;
}
extern "C" int cv_emit(u64 id,u64 status,u64 stream,u64 final,const byte * text,size_t n) {
    auto it=open_requests.find(id);
    if (it==open_requests.end()) return -1;
    auto p=it->second;
    lock g(p->mu);
    if (offline) {
        std::cout << "{\"id\":" << id << ",\"status\":" << status << ",\"body\":";
        std::cout.write(reinterpret_cast<const char *>(text),n);
        std::cout << "}\n" << std::flush;
        if (!std::cout) p->closed=true;
    } else if (!p->closed) {
        if (p->queued+n > max_output) p->closed=true;
        else {
            p->status=int(status);
            p->stream=stream!=0;
            p->chunks.emplace_back(reinterpret_cast<const char*>(text),n);
            if (stream) p->chunks.back().push_back('\n');
            p->queued+=p->chunks.back().size();
            p->done=final!=0;
        }
        p->cv.notify_one();
    }
    if (final || p->closed) open_requests.erase(it);
    return p->closed?-1:0;
}
extern "C" void cv_shutdown() {
    stopping=1;
    for (auto & item:open_requests) disconnected(item.second);
    open_requests.clear();
    {
        lock g(inbox_mu);
        for (auto & p:inbox) disconnected(p);
        inbox.clear();
    }
    if (web) web->stop();
    if (server.joinable()) server.join();
    for (auto fd:connections) shutdown(fd,SHUT_RDWR);
    for (auto & worker:workers) worker.join();
    for (auto fd:connections) close(fd);
    web.reset();
    struct stat current{};
    if (!unix_path.empty() && !lstat(unix_path.c_str(),&current) && S_ISSOCK(current.st_mode)
        && current.st_dev==bound_socket.st_dev && current.st_ino==bound_socket.st_ino)
        unlink(unix_path.c_str());
}
