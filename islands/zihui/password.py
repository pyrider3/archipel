"""Asks the system (PAM) whether a password is right. The password goes nowhere else and is not kept."""
import ctypes
import os
import pwd
import re
import threading

_P, _I = ctypes.c_void_p, ctypes.c_int


class Message(ctypes.Structure):
    _fields_ = [('style', _I), ('text', ctypes.c_char_p)]


class Answer(ctypes.Structure):
    _fields_ = [('text', _P), ('code', _I)]


Talk = ctypes.CFUNCTYPE(_I, _I, ctypes.POINTER(ctypes.POINTER(Message)), ctypes.POINTER(_P), _P)


class Conversation(ctypes.Structure):
    _fields_ = [('talk', Talk), ('data', _P)]


def service():
    return next((n for n in ('hyprlock', 'swaylock', 'login') if os.path.exists('/etc/pam.d/' + n)), 'login')


def check(password, user=None, name=None, folder=None):
    """(right, what the system said). Takes some seconds when it is wrong. folder: other PAM rules, for tests of this file."""
    pam, libc = ctypes.CDLL('libpam.so.0'), ctypes.CDLL(None)
    libc.calloc.restype = libc.strdup.restype = _P
    libc.calloc.argtypes, libc.strdup.argtypes = [ctypes.c_size_t] * 2, [ctypes.c_char_p]
    said, secret = [], password.encode()

    def talk(n, messages, answers, _data):
        out = libc.calloc(n, ctypes.sizeof(Answer))        # PAM frees it
        if not out:
            return 5
        for i in range(n):
            m = messages[i].contents
            if m.style in (1, 2):
                Answer.from_address(out + i * ctypes.sizeof(Answer)).text = libc.strdup(secret)
            else:
                said.append((m.text or b'').decode(errors='replace'))
        answers[0] = out
        return 0

    hold, handle = Talk(talk), _P()
    conversation = Conversation(hold, None)
    pam.pam_authenticate.argtypes = pam.pam_end.argtypes = [_P, _I]
    who, what = (user or pwd.getpwuid(os.getuid()).pw_name).encode(), (name or service()).encode()
    if folder:
        code = pam.pam_start_confdir(what, who, ctypes.byref(conversation), folder.encode(), ctypes.byref(handle))
    else:
        code = pam.pam_start(what, who, ctypes.byref(conversation), ctypes.byref(handle))
    if code != 0 or not handle:
        return False, '系统没有回应'
    code = pam.pam_authenticate(handle, 0)
    pam.pam_end(handle, code)
    if code == 0:
        return True, ''
    text = ' '.join(said)
    if 'locked' in text or '锁定' in text:
        n = re.search(r'(\d+) minute', text) or re.search(r'(\d+) ?分', text)
        return False, '试错太多次，' + ('%s 分钟后再试' % n[1] if n else '过一会儿再试')
    return False, '密码不对' if code in (6, 7, 10, 11) else '没能核对密码'


def ask(password, answer):
    """answer(right, text) is called from another thread."""
    def work():
        try:
            out = check(password)
        except Exception as e:
            out = False, '没能核对密码：%s' % type(e).__name__
        answer(*out)
    threading.Thread(target=work, daemon=True).start()
