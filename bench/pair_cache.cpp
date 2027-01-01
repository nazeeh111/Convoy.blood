// Fast independent evaluation of the two-request cache inequality.
// No model, scheduler, accelerator API, network, or file I/O. Read only
// dense, anonymous key labels from stdin. Return an integer per lane pair.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <vector>

namespace {
using Row = std::vector<int>;
using Counts = std::vector<std::int64_t>;

int number(int low,int high) {
    int x;
    if (!(std::cin>>x) || x<low || x>high) throw std::runtime_error("invalid pair input");
    return x;
}

struct Sequence {
    std::vector<Row> rows;
    Row prefix{0}, gap;
    int separation=65;

    Sequence(int labels,int& budget) {
        int count=number(1,8192);
        rows.resize(count+1);
        Row last(labels,-100000);
        for (int i=0;i<count;i++) {
            const int length=number(1,std::min(1024,budget));
            budget-=length;
            prefix.push_back(prefix.back()+length);
            int closest=100000;
            for (int z=0;z<length;z++) {
                int k=number(0,labels-1);
                closest=std::min(closest,i-last[k]);
                last[k]=i;
                rows[i].push_back(k);
            }
            if (!closest) throw std::runtime_error("duplicate label in one row");
            gap.push_back(closest);
            separation=std::min(separation,closest);
        }
    }

    int size() const { return static_cast<int>(rows.size())-1; }
    int len(int i) const { return static_cast<int>(rows[i].size()); }
};

// In any h consecutive rows each key occurs at most once. Thus a rectangle
// of the row intersection matrix gives the exact intersection of two unions.
// Keep only the h+2 suffix rows needed by the current grid stripe.
class Intersections {
    const Sequence& x;
    const int n;
    const int period;
    std::vector<Row> columns;
    std::vector<Counts> suffix;
public:
    Intersections(const Sequence& a,const Sequence& b,int labels,int h)
        :x(a),n(b.size()),period(h+2),columns(labels),suffix(period,Counts(n+1,0)) {
        for (int j=0;j<n;j++) for (int k:b.rows[j]) columns[k].push_back(j);
    }
    void add(int i) {
        if (i<0) return;
        auto& row=suffix[i%period];
        const auto& next=suffix[(i+1)%period];
        std::fill(row.begin(),row.end(),0);
        for (int k:x.rows[i]) for (int j:columns[k]) row[j]++;
        int current=0;
        for (int j=n-1;j>=0;j--) {
            current+=static_cast<int>(row[j]);
            row[j]=current+next[j];
        }
    }
    int common(int i,int end,int j,int stop) const {
        const auto& p=suffix[i%period];
        const auto& q=suffix[end%period];
        return static_cast<int>(p[j]-p[stop]-q[j]+q[stop]);
    }
};

constexpr int inf=std::numeric_limits<int>::max()/4;
struct Cost {
    int plain=inf;
    int priced=inf;
    void offer(int keys,int shared,int credit,Cost after) {
        const int next=std::max(after.plain,after.priced-shared);
        priced=std::min(priced,std::max(after.plain,keys-credit+next));
    }
    void partial(int keys,int shared,int credit,Cost after) {
        plain=std::min(plain,std::max(after.plain,keys-credit+
                        std::max(after.plain,after.priced-shared)));
    }
};
struct Cell { Cost x,y; };

int solve(const Sequence& a,const Sequence& b,int slots,int labels,int maximum) {
    const int m=a.size(),n=b.size();
    const int h=std::min({maximum,a.separation,b.separation});
    const int period=h+1;
    std::vector<std::vector<Cell>> grid(period,std::vector<Cell>(n+1));
    Intersections hits(a,b,labels,h);
    for (int i=m;i>=0;--i) {
        hits.add(i-1);
        for (int j=n;j>=0;--j) {
            Cell v;
            // endX and endY are exclusive. A possible partially served
            // row belongs to the lane that did not trigger this boundary.
            auto move=[&](int endX,int endY,bool tailX,bool tailY,Cost next) {
                const int ux=a.prefix[endX]-a.prefix[i];
                const int uy=b.prefix[endY]-b.prefix[j];
                const int common=hits.common(i,endX,j,endY);
                const int all=ux+uy-common;
                const int stopX=endX+int(tailX),stopY=endY+int(tailY);
                const int cap=std::max(0,(tailX ? a.len(endX) : tailY ? b.len(endY) : 0)-1);
                const int reuse=tailX ? hits.common(endX,stopX,j,endY) :
                                tailY ? hits.common(i,endX,endY,stopY) : 0;
                const int overlap=std::min(reuse,cap);
                if (i==0 && j==0) {
                    v.x.offer(all,overlap,0,next);
                    return;
                }
                // Is the just-used slot useless in the next phase? Within
                // one lane a repeated key can occur only exactly h rows on.
                const bool prevX=i>0 && !(stopX-i==h && a.gap[stopX-1]==h)
                                  && !hits.common(i-1,i,j,stopY);
                const bool prevY=j>0 && !(stopY-j==h && b.gap[stopY-1]==h)
                                  && !hits.common(i,stopX,j-1,j);
                const int cx=slots-int(prevX),cy=slots-int(prevY);
                v.x.offer(all,overlap,cx,next);
                v.y.offer(all,overlap,cy,next);
                // For the unpriced bound only the last use of the first
                // row of the other lane is guaranteed. It may be shared.
                if (endY==j) {
                    v.x.partial(all,0,cx,{next.plain,next.plain});
                } else {
                    const int inside=hits.common(i,endX,j,j+1);
                    const int out=tailX ? hits.common(endX,stopX,j,j+1) : 0;
                    const int need=all-b.len(j)+inside+int(inside==0);
                    const int count=reuse-out+int(!inside && out);
                    v.x.partial(need,std::min(cap,count),cx,next);
                }
                if (endX==i) {
                    v.y.partial(all,0,cy,{next.plain,next.plain});
                } else {
                    const int inside=hits.common(i,i+1,j,endY);
                    const int out=tailY ? hits.common(i,i+1,endY,stopY) : 0;
                    const int need=all-a.len(i)+inside+int(inside==0);
                    const int count=reuse-out+int(!inside && out);
                    v.y.partial(need,std::min(cap,count),cy,next);
                }
            };
            if (m-i<=h && n-j<=h) {
                move(m,n,false,false,{0,0});
            } else {
                if (m-i>=h) {
                    const auto& after=grid[(i+h)%period];
                    for (int k=0;k<h && j+k<=n;k++)
                        move(i+h,j+k,false,j+k<n,after[j+k].x);
                }
                if (n-j>=h) {
                    for (int k=0;k<h && i+k<=m;k++)
                        move(i+k,j+h,i+k<m,false,grid[(i+k)%period][j+h].y);
                }
            }
            if (!i && !j) return v.x.priced;
            v.x.priced=std::max(v.x.plain,v.x.priced);
            v.y.priced=std::max(v.y.plain,v.y.priced);
            grid[i%period][j]=v;
        }
    }
    throw std::runtime_error("missing first state");
}
} // namespace

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    try {
        const int cases=number(1,16384);
        for (int c=0;c<cases;c++) {
            const int n=number(2,16), slots=number(1,65536);
            const int maximum=number(1,64),labels=number(1,65536);
            std::vector<Sequence> lanes;
            int budget=1<<22;
            for (int i=0;i<n;i++) lanes.emplace_back(labels,budget);
            for (int i=0;i<n;i++) for (int j=i+1;j<n;j++) {
                int value=solve(lanes[i],lanes[j],slots,labels,maximum);
                std::cout<<c<<' '<<i<<' '<<j<<' '<<value<<'\n';
            }
            std::cout.flush();
        }
        if (!(std::cin>>std::ws).eof()) throw std::runtime_error("trailing data");
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 1;
    }
}
