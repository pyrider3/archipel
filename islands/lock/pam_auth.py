"""Linux PAM password verification via ctypes (libpam.so.0), running off the UI thread."""
import ctypes
import ctypes.util
import getpass
import os
import threading
from pathlib import Path

PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2
PAM_ERROR_MSG = 3
PAM_TEXT_INFO = 4
PAM_CONV_ERR = 19


class PamMessage(ctypes.Structure):
    _fields_ = [
        ('msg_style', ctypes.c_int),
        ('msg', ctypes.c_char_p),
    ]


class PamResponse(ctypes.Structure):
    _fields_ = [
        ('resp', ctypes.c_void_p),
        ('resp_retcode', ctypes.c_int),
    ]


CONV_FUNC = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.POINTER(PamMessage)),
    ctypes.POINTER(ctypes.POINTER(PamResponse)),
    ctypes.c_void_p,
)


class PamConv(ctypes.Structure):
    _fields_ = [
        ('conv', CONV_FUNC),
        ('appdata_ptr', ctypes.c_void_p),
    ]


class PamHandle(ctypes.Structure):
    _fields_ = [('handle', ctypes.c_void_p)]


def _load_libs():
    pam_name = ctypes.util.find_library('pam') or 'libpam.so.0'
    c_name = ctypes.util.find_library('c') or 'libc.so.6'
    libpam = ctypes.CDLL(pam_name)
    libc = ctypes.CDLL(c_name)

    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.calloc.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    libc.strdup.restype = ctypes.c_void_p

    libpam.pam_start.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.POINTER(PamConv),
        ctypes.POINTER(PamHandle),
    ]
    libpam.pam_start.restype = ctypes.c_int

    libpam.pam_authenticate.argtypes = [PamHandle, ctypes.c_int]
    libpam.pam_authenticate.restype = ctypes.c_int

    libpam.pam_end.argtypes = [PamHandle, ctypes.c_int]
    libpam.pam_end.restype = ctypes.c_int

    libpam.pam_strerror.argtypes = [PamHandle, ctypes.c_int]
    libpam.pam_strerror.restype = ctypes.c_char_p
    return libpam, libc


def default_service():
    for name in ('swaylock', 'hyprlock', 'login'):
        if Path('/etc/pam.d', name).exists():
            return name
    return 'login'


def verify(password, username=None, service=None):
    """Verify password synchronously via PAM. Returns (ok: bool, message: str)."""
    if not isinstance(password, str):
        return False, '无效密码'
    user = username or os.environ.get('USER') or getpass.getuser()
    svc = service or default_service()
    pw_bytes = password.encode('utf-8')
    try:
        libpam, libc = _load_libs()
    except OSError as e:
        return False, 'PAM 不可用: %s' % e

    @CONV_FUNC
    def _conv(num_msg, msg_ptr, resp_ptr, _appdata):
        if num_msg <= 0:
            return PAM_CONV_ERR
        buf = libc.calloc(num_msg, ctypes.sizeof(PamResponse))
        if not buf:
            return PAM_CONV_ERR
        arr = ctypes.cast(buf, ctypes.POINTER(PamResponse))
        for i in range(num_msg):
            style = msg_ptr[i].contents.msg_style
            if style in (PAM_PROMPT_ECHO_OFF, PAM_PROMPT_ECHO_ON):
                dup = libc.strdup(pw_bytes)
                if not dup:
                    return PAM_CONV_ERR
                arr[i].resp = dup
                arr[i].resp_retcode = 0
            else:
                arr[i].resp = None
                arr[i].resp_retcode = 0
        resp_ptr[0] = arr
        return PAM_SUCCESS

    handle = PamHandle()
    conv = PamConv(_conv, None)
    ret = libpam.pam_start(svc.encode('utf-8'), user.encode('utf-8'), ctypes.byref(conv), ctypes.byref(handle))
    if ret != PAM_SUCCESS:
        return False, '无法启动认证服务'
    try:
        auth_ret = libpam.pam_authenticate(handle, 0)
        if auth_ret == PAM_SUCCESS:
            return True, ''
        raw = libpam.pam_strerror(handle, auth_ret)
        msg = raw.decode('utf-8', errors='replace') if raw else '密码不对'
        return False, msg
    finally:
        libpam.pam_end(handle, ret)


def verify_async(password, callback, username=None, service=None):
    """Run PAM verification in a daemon thread and invoke callback(ok, msg)."""
    def _work():
        ok, msg = verify(password, username=username, service=service)
        callback(ok, msg)
    threading.Thread(target=_work, daemon=True).start()
