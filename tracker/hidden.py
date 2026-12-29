"""프로그램을 화면에 보이지 않는 별도 데스크톱에서 실행한다 (Windows 전용).

넥슨 랭킹은 헤드리스 브라우저를 막으므로 일반 브라우저를 써야 한다. 창이 사용 중인 화면을 가리거나
포커스를 빼앗지 않도록 띄우는 자리만 옮긴다. 브라우저가 사이트에 보내는 정보는 바꾸지 않는다.
"""
import ctypes, subprocess
from ctypes import wintypes as w


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("r1", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), ("x", w.DWORD), ("y", w.DWORD), ("xs", w.DWORD),
                ("ys", w.DWORD), ("xc", w.DWORD), ("yc", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD), ("show", w.WORD), ("cb2", w.WORD),
                ("r2", ctypes.c_void_p), ("i", w.HANDLE), ("o", w.HANDLE), ("e", w.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def run(cmd: list[str], timeout: float, name: str = "EtaCrawl") -> int:
    """끝날 때까지 기다려 종료 코드를 돌려준다. 시간이 지나면 자식까지 끝내고 TimeoutExpired를 낸다."""
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    u.CreateDesktopW.restype, u.CreateDesktopW.argtypes = w.HANDLE, [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
    u.CloseDesktop.argtypes = [w.HANDLE]
    k.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR,
                                 ctypes.POINTER(STARTUPINFO), ctypes.POINTER(PROCESS_INFORMATION)]
    k.WaitForSingleObject.argtypes, k.CloseHandle.argtypes = [w.HANDLE, w.DWORD], [w.HANDLE]
    k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    desk = u.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    if not desk:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        si, pi = STARTUPINFO(cb=ctypes.sizeof(STARTUPINFO), desktop=name), PROCESS_INFORMATION()
        if not k.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd)), None, None, False,
                                subprocess.CREATE_NO_WINDOW, None, None, ctypes.byref(si), ctypes.byref(pi)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if k.WaitForSingleObject(pi.process, int(timeout * 1000)) != 0:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pi.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                raise subprocess.TimeoutExpired(cmd, timeout)
            code = w.DWORD()
            k.GetExitCodeProcess(pi.process, ctypes.byref(code))
            return code.value
        finally:
            k.CloseHandle(pi.thread)
            k.CloseHandle(pi.process)
    finally:
        u.CloseDesktop(desk)
