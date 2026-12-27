#pragma once
#include "httplib.h"
#include <unistd.h>

// The same HTTP parser and handlers can run over already-connected local
// sockets. Useful for supervised processes and for tests without a listener.
class ConvoyHttp final : public httplib::Server {
public:
    // stop() takes ownership of this duplicate. httplib checks the
    // service descriptor before invoking a chunked response provider.
    bool adopt(int fd) {
        svr_sock_=dup(fd);
        return svr_sock_!=-1;
    }
    void serve_connection(int fd);
};
