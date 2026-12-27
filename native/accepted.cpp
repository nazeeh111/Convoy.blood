// SocketStream is defined in the pinned library's implementation file.
// Build this translation unit in place of compiling httplib.cpp separately.
#include "accepted.hpp"
#include "httplib.cpp"
#include <poll.h>

void ConvoyHttp::serve_connection(int fd) {
    serve_guarded([&]() {
        httplib::detail::SocketStream stream(fd, 15, 0, 10, 0);
        for (;;) {
            size_t pending = 0;
            stream.buffered_data(pending);
            if (!pending) {
                pollfd p{fd, POLLIN, 0};
                int result;
                do { result = poll(&p,1,-1); } while (result<0 && errno==EINTR);
                if (result<=0 || !(p.revents & POLLIN)) break;
            }
            bool closed=false;
            if (!process_request(stream,"127.0.0.1",0,"127.0.0.1",0,false,closed,nullptr)
                || closed) break;
        }
        return true;
    });
    shutdown(fd,SHUT_RDWR);
}
