  if (auto channel = std::getenv("CONVOY_RUNNER_FD")) {
    const int pipe_fd = std::atoi(channel);
    std::unique_ptr<TaskQueue> queue(new_task_queue());
    while (!is_stopping()) {
      char b=0;
      iovec part{&b,1};
      alignas(cmsghdr) unsigned char rights[CMSG_SPACE(sizeof(int))]{};
      msghdr msg{};
      msg.msg_iov=&part;
      msg.msg_iovlen=1;
      msg.msg_control=rights;
      msg.msg_controllen=sizeof(rights);
      auto n=recvmsg(pipe_fd,&msg,0);
      if(n<0 && errno==EINTR) continue;
      if(n!=1) break;
      auto h=CMSG_FIRSTHDR(&msg);
      if(!h || h->cmsg_level!=SOL_SOCKET || h->cmsg_type!=SCM_RIGHTS ||
         h->cmsg_len!=CMSG_LEN(sizeof(int)) || (msg.msg_flags & MSG_CTRUNC)) break;
      int fd;
      std::memcpy(&fd,CMSG_DATA(h),sizeof(fd));
      if(!admit_accepted_socket(fd)) continue;
      if(!queue->enqueue([this,fd]{ process_and_close_socket(fd); })) close(fd);
    }
    queue->shutdown();
    return true;
  }
