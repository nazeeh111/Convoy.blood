// Optional search for verification-cost certificates. The Python checker
// verifies the final nonnegative integer prices without trusting this solver.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <utility>
#include <vector>

namespace {
using I = std::int64_t;
constexpr int keys=24;
constexpr I inf=I(1)<<50;

int read_int(int limit) {
    int value=-1;
    if (std::scanf("%d",&value)!=1 || value<0 || value>limit) std::exit(2);
    return value;
}

struct Edge {
    int start, end;
    unsigned must, need;
};
struct Mask {
    unsigned bits;
    I cost;
};
struct Frame {
    std::vector<std::vector<Edge>> graph;
    std::array<std::vector<Mask>,3> masks;
};

template<class Action>
void each(unsigned value,Action act) {
    while (value) {
        act(__builtin_ctz(value));
        value&=value-1;
    }
}

struct Search {
    const int n, steps;
    const std::vector<Frame> frames;
    std::vector<int> prices,gradient;

    int index(int w,int lane) const { return keys*(w*(n+1)+lane); }

    I path(int lane) {
        // Backward distances and the minimizing transition from each node.
        std::array<I,32> tail{},here{};
        std::array<std::array<int,32>,31> choice{};
        tail.fill(inf);
        tail[steps]=0;
        for (int w=steps-1;w>=0;--w) {
            here.fill(inf);
            const auto & edges=frames[w].graph[lane];
            int own=index(w,lane), shared=index(w,n);
            for (size_t j=0;j<edges.size();++j) {
                const auto & e=edges[j];
                I cost=tail[e.end];
                if (cost==inf) continue;
                each(e.need,[&](int k){cost+=prices[own+k];});
                each(e.must,[&](int k){cost-=prices[shared+k];});
                if (cost<here[e.start]) {
                    here[e.start]=cost;
                    choice[w][e.start]=int(j);
                }
            }
            tail=here;
        }
        if (tail[0]==inf) std::exit(3);
        int pos=0;
        for (int w=0;w<steps;++w) {
            const auto & e=frames[w].graph[lane].at(choice[w][pos]);
            int own=index(w,lane), shared=index(w,n);
            each(e.need,[&](int k){++gradient[own+k];});
            each(e.must,[&](int k){--gradient[shared+k];});
            pos=e.end;
        }
        if (pos!=steps) std::exit(4);
        return tail[0];
    }

    I unions(int w) {
        std::array<I,keys> cost{};
        for (int k=0;k<keys;++k) {
            cost[k]=prices[index(w,n)+k];
            for (int i=0;i<n;++i) cost[k]-=prices[index(w,i)+k];
        }
        I total=0;
        for (const auto & row:frames[w].masks) {
            I low=inf;
            unsigned best=0;
            for (const auto & option:row) {
                I value=option.cost;
                each(option.bits,[&](int k){value+=cost[k];});
                if (value<low) {
                    best=option.bits;
                    low=value;
                }
            }
            total+=low;
            each(best,[&](int k){
                ++gradient[index(w,n)+k];
                for (int i=0;i<n;++i) --gradient[index(w,i)+k];
            });
        }
        return total;
    }

    void solve(int rounds) {
        I best=-inf;
        int at=-1;
        std::vector<int> saved;
        for (int t=0;t<=rounds;++t) {
            std::fill(gradient.begin(),gradient.end(),0);
            I cost=0;
            for (int lane=0;lane<n;++lane) cost+=path(lane);
            for (int w=0;w<steps;++w) cost+=unions(w);
            if (cost>best) {
                best=cost;
                saved=prices;
                at=t;
            }
            const int step=std::max(1,std::min(32,128/n)>>(t/64));
            for (size_t j=0;j<prices.size();++j)
                prices[j]=std::max(0,prices[j]+step*gradient[j]);
        }
        std::printf("%lld %d",static_cast<long long>(best),at);
        for (int x:saved) std::printf(" %d",x);
        std::printf("\n");
    }
};
} // namespace

int main() {
    int n=read_int(16), steps=read_int(31), rounds=read_int(512);
    if (!n || !steps) return 2;
    std::vector<Frame> frames(steps);
    for (auto & f:frames) {
        f.graph.resize(n);
        for (auto & list:f.graph) {
            int count=read_int(128);
            for (int k=0;k<count;++k) {
                int a=read_int(steps), b=read_int(steps);
                unsigned must=read_int((1<<keys)-1), need=read_int((1<<keys)-1);
                list.push_back(Edge{a,b,must,need});
            }
        }
        for (int l=0;l<3;++l) {
            int count=read_int(256);
            if (!count) return 2;
            for (int j=0;j<count;++j) {
                unsigned mask=read_int(255);
                I charge=256*read_int(8);
                f.masks[l].push_back(Mask{mask<<(8*l),charge});
            }
        }
    }
    std::vector<int> blank(steps*(n+1)*keys);
    Search solver{n,steps,std::move(frames),blank,blank};
    solver.solve(rounds);
    return 0;
}
