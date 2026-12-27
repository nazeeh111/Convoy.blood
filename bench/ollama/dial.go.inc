
// A single benchmark model and one runner per isolated Ollama process.
// DisableKeepAlives stays enabled. Each dial transfers a fresh descriptor.
var localBridge struct {
    sync.Mutex
    socket *os.File
}

func attachBenchRunner(cmd *exec.Cmd) (*os.File, error) {
    pair,err:=syscall.Socketpair(syscall.AF_UNIX,syscall.SOCK_DGRAM,0)
    if err!=nil{return nil,err}
    syscall.CloseOnExec(pair[0])
    syscall.CloseOnExec(pair[1])
    file:=os.NewFile(uintptr(pair[1]),"runner-in")
    cmd.ExtraFiles=[]*os.File{file}
    cmd.Env=append(cmd.Env,"CONVOY_RUNNER_FD=3")
    localBridge.Lock()
    defer localBridge.Unlock()
    if localBridge.socket!=nil {localBridge.socket.Close()}
    localBridge.socket=os.NewFile(uintptr(pair[0]),"runner-out")
    return file,nil
}

func benchDial(ctx context.Context,network,address string)(net.Conn,error){
    if err:=ctx.Err();err!=nil{return nil,err}
    localBridge.Lock()
    defer localBridge.Unlock()
    if localBridge.socket==nil {return nil,errors.New("no runner attached")}
    pair,err:=syscall.Socketpair(syscall.AF_UNIX,syscall.SOCK_STREAM,0)
    if err!=nil{return nil,err}
    syscall.CloseOnExec(pair[0])
    f:=os.NewFile(uintptr(pair[0]),"http-client")
    defer f.Close()
    defer syscall.Close(pair[1])
    if err:=syscall.Sendmsg(int(localBridge.socket.Fd()),[]byte{1},syscall.UnixRights(pair[1]),nil,0);err!=nil{
        return nil,err
    }
    return net.FileConn(f)
}
