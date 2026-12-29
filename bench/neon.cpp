// Compare independent-input register tiles to the same linked GGML function
// used by Convoy. Inputs, file offsets, sizes and all work are deterministic.
#include "../native/f32_neon.hpp"
#include <ggml-cpu.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <ctime>
#include <iostream>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

using Bytes = std::vector<std::uint8_t>;
using Floats = std::vector<float>;
using u64 = std::uint64_t;
constexpr float marker = -89127.375f;

void require(bool ok, const char * why) {
    if (!ok) throw std::runtime_error(why);
}

float sample(std::mt19937 & rng, int kind, int index, bool input) {
    auto value = static_cast<int>(rng() % 65537) - 32768;
    switch (kind) {
        case 1: return std::ldexp(static_cast<float>(value), static_cast<int>(rng() % 61) - 45);
        case 2: return input ? 1.f : ((index / 16 % 2) ? -1.f : 1.f) * (1 + index % 16);
        case 3: return (index % 3) ? (value < 0 ? -0.f : 0.f) : value * std::numeric_limits<float>::denorm_min();
        default: return value / 32768.f;
    }
}

struct Case {
    int rows, cols, n;
    Floats weights, vectors, ref, candidate;
    std::array<const float *,8> x{};
    std::array<float *,8> y{};
    ggml_vec_dot_t dot;

    Case(int r, int c, int width, int kind, std::mt19937 & rng)
        : rows(r), cols(c), n(width), weights(r*c), vectors(8*(c+1)),
          ref(8*(r+2),marker), candidate(ref), dot(ggml_get_type_traits_cpu(GGML_TYPE_F32)->vec_dot) {
        require(dot != nullptr, "GGML missing F32 dot");
        for (int i = 0; i < r*c; ++i) weights[i] = sample(rng,kind,i,false);
        for (int i = 0; i < 8*(c+1); ++i) vectors[i] = sample(rng,kind,i,true);
        for (int j = 0; j < 8; ++j) {
            x[j] = vectors.data() + j*(c+1) + 1;
            y[j] = candidate.data() + j*(r+2) + 1;
        }
    }

    const std::uint8_t * data() const {
        return reinterpret_cast<const std::uint8_t *>(weights.data());
    }

    // Neither arm may be hoisted out of the timed loop or eliminated.
    __attribute__((noinline)) void baseline() {
        for (int i = 0; i < rows; ++i)
            for (int j = 0; j < n; ++j)
                dot(cols,&ref[j*(rows+2)+1+i],0,&weights[i*cols],0,x[j],0,1);
    }
    __attribute__((noinline)) void tiled(const std::uint8_t * matrix) {
        require(convoy_neon::project(matrix,x.data(),y.data(),rows,cols,n),"unexpected fallback");
    }
    void check() const {
        if (std::memcmp(ref.data(),candidate.data(),ref.size()*sizeof(float))) {
            throw std::runtime_error("different result or overwritten guard at width " + std::to_string(n)
                                     + " and columns " + std::to_string(cols));
        }
    }
};

void check_all() {
    std::mt19937 rng(962991);
    u64 cases=0,outputs=0,fallbacks=0;
    for (int n=2; n<=8; ++n) {
        for (int c : {64,80,96,112,128,144,192,256,384,512,768,1024,1536,2048,3072,4080,4096}) {
            for (int r : {1,3,17}) {
                for (int kind=0; kind<4; ++kind) {
                    Case work(r,c,n,kind,rng);
                    work.baseline();
                    Bytes shifted(sizeof(float)*work.weights.size()+16);
                    for (int off : {0,1,3,4,7,15}) {
                        std::memcpy(shifted.data()+off,work.data(),work.weights.size()*sizeof(float));
                        std::fill(work.candidate.begin(),work.candidate.end(),marker);
                        work.tiled(shifted.data()+off);
                        work.check();
                        ++cases;
                        outputs+=r*n;
                    }
                }
            }
        }
    }
    for (int n : {0,1,2,4,8,9}) {
        for (int cols : {0,16,48,63,64,65,4095,4096,4112}) {
            if (n>=2 && n<=8 && (cols==64 || cols==4096)) continue;
            require(!convoy_neon::project(nullptr,nullptr,nullptr,1,cols,n),"expected fallback");
            ++fallbacks;
        }
    }
    require(!convoy_neon::project(nullptr,nullptr,nullptr,0,64,4),"zero-row check");
    std::cerr << cases << " cases, " << outputs << " bitwise F32 results, "
              << fallbacks+1 << " fallback checks\n";
}

u64 now(clockid_t id) {
    timespec t;
    require(clock_gettime(id,&t)==0,"clock unavailable");
    return u64(t.tv_sec)*1000000000+t.tv_nsec;
}

struct Timing { u64 thread, elapsed; };

Timing time_one(Case & work, bool tile, int count) {
    const auto start=now(CLOCK_MONOTONIC);
    const auto before=now(CLOCK_THREAD_CPUTIME_ID);
    if (tile) {
        for (int i=0; i<count; ++i) work.tiled(work.data());
    } else {
        for (int i=0; i<count; ++i) work.baseline();
    }
    const auto cpu=now(CLOCK_THREAD_CPUTIME_ID)-before;
    const auto wall=now(CLOCK_MONOTONIC)-start;
    require(cpu>0 && wall>0,"clock resolution insufficient");
    return {cpu,wall};
}

void measure() {
    std::mt19937 rng(25119);
    std::cout << "inputs,rows,cols,pair,tile_first,iterations,ggml_cpu_ns,tile_cpu_ns,ggml_wall_ns,tile_wall_ns\n";
    for (int pair=0; pair<12; ++pair) {
        std::vector<std::array<int,2>> grid;
        for (int c : {64,256,1024,4096})
            for (int n=2; n<=8; ++n) grid.push_back({c,n});
        // Use a fixed shuffle across standard library implementations.
        for (std::size_t j=grid.size(); j>1; --j) std::swap(grid[j-1],grid[rng()%j]);
        for (auto [c,n] : grid) {
            constexpr int r=64;
            const int count=(1<<24)/(c*r*n);
            const bool first=(pair+n)%2;
            Case work(r,c,n,0,rng);
            work.baseline();
            work.tiled(work.data());
            work.check();
            auto a=time_one(work,first,count);
            auto b=time_one(work,!first,count);
            work.check();
            if (first) std::swap(a,b);
            std::cout << n << ',' << r << ',' << c << ',' << pair << ',' << first << ',' << count << ','
                      << a.thread << ',' << b.thread << ',' << a.elapsed << ',' << b.elapsed << '\n';
        }
    }
}

} // namespace

int main(int argc, char ** argv) {
    try {
        require(convoy_neon::available,"requires Apple arm64 NEON, FMA and the pinned CPU build");
        require(argc==1 || (argc==2 && std::string(argv[1])=="--measure"),"expected optional --measure");
        check_all();
        if (argc==2) measure();
        return 0;
    } catch (const std::exception & e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
