#pragma once

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sys/resource.h>
#include <unistd.h>
#ifdef __APPLE__
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <libproc.h>
#else
#include <fstream>
#include <string>
#endif

// Never substitute submitted read lengths for storage counters. Negative is
// unavailable. The device counter includes all other processes on that disk.
namespace counters {
inline int64_t peak(int pid) {
    if (pid==0 || pid==getpid()) {
        rusage r{};
        if (getrusage(RUSAGE_SELF,&r)) return -1;
#ifdef __APPLE__
        return r.ru_maxrss;
#else
        return r.ru_maxrss*1024;
#endif
    }
#ifdef __APPLE__
    rusage_info_v4 r{};
    if (proc_pid_rusage(pid,RUSAGE_INFO_V4,reinterpret_cast<rusage_info_t *>(&r))) return -1;
    // Live resident sample, not lifetime peak. The harness also takes wait4.
    return r.ri_resident_size;
#else
    std::ifstream f("/proc/"+std::to_string(pid)+"/status");
    std::string line;
    while (std::getline(f,line)) {
        long long kb;
        if (std::sscanf(line.c_str(),"VmHWM: %lld kB",&kb)==1) return kb*1024;
    }
    return -1;
#endif
}

inline int64_t disk(int pid) {
    if (pid==0) pid=getpid();
#ifdef __APPLE__
    rusage_info_v4 r{};
    if (proc_pid_rusage(pid,RUSAGE_INFO_V4,reinterpret_cast<rusage_info_t *>(&r))) return -1;
    return r.ri_diskio_bytesread;
#else
    std::ifstream f("/proc/"+std::to_string(pid)+"/io");
    std::string name;
    int64_t bytes;
    while (f >> name >> bytes) if (name=="read_bytes:") return bytes;
    return -1;
#endif
}

#ifdef __APPLE__
struct Device {
    io_object_t handle=IO_OBJECT_NULL;
    Device() {
        const char * wanted=std::getenv("CONVOY_DEVICE");
        if (!wanted) wanted="disk0";
        io_iterator_t drivers{};
        if (IOServiceGetMatchingServices(kIOMainPortDefault,IOServiceMatching("IOBlockStorageDriver"),&drivers)
            != KERN_SUCCESS) return;
        while (auto driver=IOIteratorNext(drivers)) {
            io_iterator_t children{};
            if (IORegistryEntryGetChildIterator(driver,kIOServicePlane,&children)==KERN_SUCCESS) {
                while (auto child=IOIteratorNext(children)) {
                    auto name=IORegistryEntryCreateCFProperty(child,CFSTR("BSD Name"),kCFAllocatorDefault,0);
                    char bsd[128]{};
                    if (name && CFGetTypeID(name)==CFStringGetTypeID() &&
                        CFStringGetCString(static_cast<CFStringRef>(name),bsd,sizeof(bsd),kCFStringEncodingUTF8)
                        && !std::strcmp(wanted,bsd)) handle=driver;
                    if (name) CFRelease(name);
                    IOObjectRelease(child);
                }
                IOObjectRelease(children);
            }
            if (handle) break;
            IOObjectRelease(driver);
        }
        IOObjectRelease(drivers);
    }
    ~Device() { if(handle) IOObjectRelease(handle); }
    int64_t get(bool ops) const {
        if (!handle) return -1;
        auto stats=IORegistryEntryCreateCFProperty(handle,CFSTR("Statistics"),kCFAllocatorDefault,0);
        int64_t n=-1;
        if (stats && CFGetTypeID(stats)==CFDictionaryGetTypeID()) {
            auto found=CFDictionaryGetValue(static_cast<CFDictionaryRef>(stats),
                                            ops?CFSTR("Operations (Read)"):CFSTR("Bytes (Read)"));
            if (found && CFGetTypeID(found)==CFNumberGetTypeID())
                CFNumberGetValue(static_cast<CFNumberRef>(found),kCFNumberSInt64Type,&n);
        }
        if (stats) CFRelease(stats);
        return n;
    }
};
#endif

inline int64_t device(bool ops=false) {
#ifdef __APPLE__
    static Device disk;
    return disk.get(ops);
#else
    const char * name=std::getenv("CONVOY_DEVICE");
    if (!name || !*name || std::strchr(name,'/') || std::strstr(name,"..")) return -1;
    std::ifstream in(std::string("/sys/block/")+name+"/stat");
    int64_t reads, merged, sectors;
    if (!(in>>reads>>merged>>sectors)) return -1;
    return ops?reads:sectors*512;
#endif
}

inline int64_t delta(int64_t first,int64_t last) {
    return first<0 || last<first ? -1 : last-first;
}
} // namespace counters
