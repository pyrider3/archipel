import array,fcntl,mmap,os,select,socket,struct,time
import sys as _s;_s.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'kit'))
from pix import SCALE,follow,dots  # noqa: E402

def serve(factory,state,name,max_width,height,headless=False):
    state.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=open(state/(name+'.lock'),'w')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return
    follow()
    path=state/(name+'.sock');path.unlink(missing_ok=True)
    server=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET);server.bind(str(path));os.chmod(path,0o600);server.listen(8)
    clients={};last_move=0.0;bar=factory();last=time.monotonic();next_frame=last;last_paint=0;frame=None;generation=0;wanted=True;rest=.1
    def close(conn):
        item=clients.pop(conn)
        conn.close();item['pixels'].close();os.close(item['fd'])
    while True:
        # from picture to picture (60 Hz) while something moves; idle at 10 Hz (the bar pokes us when there is input)
        ready,_,_=select.select([server]+list(clients),[],[],(max(.002,next_frame-time.monotonic()) if time.monotonic()-last_move<.4 else rest) if wanted else .25)
        for conn in ready:
            if conn is server:
                peer,_=server.accept();fd=os.memfd_create('status-capsule',os.MFD_ALLOW_SEALING)
                os.ftruncate(fd,dots(max_width)*dots(height)*4);fcntl.fcntl(fd,fcntl.F_ADD_SEALS,fcntl.F_SEAL_SHRINK)
                clients[peer]=dict(fd=fd,pixels=mmap.mmap(fd,dots(max_width)*dots(height)*4),pending=False,width=0,hello=False,last_generation=-1)
                continue
            try:
                msg=conn.recv(128)
                if not msg:close(conn);continue
                kind,value=struct.unpack('<II',msg[:8])
                if kind==1:
                    if value!=1:close(conn);continue
                    clients[conn]['hello']=True
                elif kind==2:clients[conn]['pending']=True
            except (OSError,ValueError,struct.error):close(conn)
        # a picture is asked for when the last one has been seen: not while the bar is hidden or covered
        wanted=any(i['pending'] or i['width']==0 for i in clients.values())
        current=time.monotonic()
        moving=bar.step(current-last,time.time());last=current
        if moving and moving!='slow':last_move=current
        rest=1/28 if moving=='slow' or rest<.1 and moving else .1          # the bar wakes us when the pointer comes
        if (clients or headless) and current>=next_frame and ((wanted and moving) or current-last_paint>(.5 if wanted else 1) or frame is None):
            frame=bar.paint();generation+=1;last_paint=current;next_frame=current+1/60
        elif current>=next_frame:next_frame=current+1/60
        for conn,item in list(clients.items()):
            if not item['hello'] or frame is None:continue
            width,pixels=frame[0],frame[1];fh=frame[2] if len(frame)>2 else height
            try:
                if item['width']==0 or (item['pending'] and (item['width'],item.get('h'))!=(width,fh)):
                    conn.sendmsg([struct.pack('<IIIId',1,0,dots(width),dots(fh),SCALE)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[item['fd']]))]);item['width']=width;item['h']=fh
                if item['pending'] and item['last_generation'] != generation:
                    item['last_generation'] = generation
                    item['pixels'].seek(0);item['pixels'].write(pixels)
                    conn.send(struct.pack('<II',2,0));item['pending']=False
            except OSError:close(conn)
