/* Read the recognized text aloud with Microsoft Edge's online neural voices
 * (the same "Read aloud" voices Edge uses; zh-CN-XiaoxiaoNeural by default).
 *
 * The program ships its own small Python (embeddable CPython + edge-tts) under
 * "edge" next to the executable. For each utterance a worker thread starts
 *   edge\python\python.exe  edge\edge_speak.py  <temp.mp3>
 * feeds the text as UTF-8 on standard input, waits for the MP3, then plays it
 * through MCI (winmm) and deletes it. The worker blocks; the panel keeps
 * drawing, and tts_stop() kills the worker's python and stops playback.
 *
 * Unlike Piper this needs the network and sends the recognized text to
 * Microsoft's speech service. The voice and rate can be changed with the
 * environment variables SNIPLITE_TTS_VOICE and SNIPLITE_TTS_RATE. */
#include "tts.h"
#include "config.h"
#include <mmsystem.h>

#define EDGE_DIR L"edge"
#define EDGE_PY L"python\\python.exe"
#define EDGE_SCRIPT L"edge_speak.py"

static WCHAR g_python[1024];
static WCHAR g_script[1024];
static WCHAR g_voice[TTS_VOICE_CAP];
static WCHAR g_rate[16];
static bool g_punct;
static bool g_prepared, g_ok;

static CRITICAL_SECTION g_lock;
static bool g_lock_ready;
static HANDLE g_thread; /* the worker, alive while g_active */
static HANDLE g_child;  /* python.exe while it runs */
static bool g_active;
static bool g_stop;
static bool g_playing;
static WCHAR g_alias[64];
static bool g_failed;
static unsigned g_seq;

static bool file_exists(const WCHAR *path)
{
    DWORD a = GetFileAttributesW(path);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

static bool prepare_paths(void)
{
    WCHAR exe_dir[1024];
    DWORD n = GetModuleFileNameW(NULL, exe_dir, COUNTOF(exe_dir));
    if (!n || n >= COUNTOF(exe_dir))
        return false;
    WCHAR *slash = wcsrchr(exe_dir, L'\\');
    if (!slash)
        return false;
    *slash = 0;
    wsprintfW(g_python, L"%s\\%s\\%s", exe_dir, EDGE_DIR, EDGE_PY);
    wsprintfW(g_script, L"%s\\%s\\%s", exe_dir, EDGE_DIR, EDGE_SCRIPT);
    return file_exists(g_python) && file_exists(g_script);
}

typedef struct {
    WCHAR *text;
    WCHAR mp3[1024];
    WCHAR alias[64];
    unsigned seq;    /* generation: an outdated worker must not touch shared state */
} Job;

static void mci(const WCHAR *cmd)
{
    mciSendStringW(cmd, NULL, 0, NULL);
}

static DWORD WINAPI worker(LPVOID arg)
{
    Job *j = (Job *)arg;
    HANDLE rd = NULL, wr = NULL, nul = NULL, th = NULL, proc = NULL;
    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    bool stopped = false, opened = false, failed = false;
    WCHAR cmd[2048];
    if (!CreatePipe(&rd, &wr, &sa, 0))
        goto done;
    SetHandleInformation(wr, HANDLE_FLAG_INHERIT, 0); /* the child reads rd only, so EOF arrives */
    nul = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    if (nul == INVALID_HANDLE_VALUE) {
        nul = NULL;
        failed = true;
        goto done;
    }
    STARTUPINFOW si = {sizeof si};
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    si.hStdInput = rd;
    si.hStdOutput = nul;
    si.hStdError = nul;
    PROCESS_INFORMATION pi;
    Str line = {0};
    str_add_quoted(&line, g_python);
    str_add(&line, L" -X utf8 ");
    str_add_quoted(&line, g_script);
    str_add(&line, L" ");
    str_add_quoted(&line, j->mp3);
    /* Pass the Preferences choices to edge_speak.py through its environment.
     * Restore afterwards; one worker runs at a time, so this is safe here. */
    WCHAR old_voice[512], old_rate[64], old_punct[16];
    DWORD n_old = GetEnvironmentVariableW(L"SNIPLITE_TTS_VOICE", old_voice, COUNTOF(old_voice));
    bool had_voice = n_old > 0 && n_old < COUNTOF(old_voice);
    n_old = GetEnvironmentVariableW(L"SNIPLITE_TTS_RATE", old_rate, COUNTOF(old_rate));
    bool had_rate = n_old > 0 && n_old < COUNTOF(old_rate);
    n_old = GetEnvironmentVariableW(L"SNIPLITE_TTS_PUNCT", old_punct, COUNTOF(old_punct));
    bool had_punct = n_old > 0 && n_old < COUNTOF(old_punct);
    SetEnvironmentVariableW(L"SNIPLITE_TTS_VOICE", g_voice);
    SetEnvironmentVariableW(L"SNIPLITE_TTS_RATE", g_rate);
    SetEnvironmentVariableW(L"SNIPLITE_TTS_PUNCT", g_punct ? L"1" : L"0");
    BOOL made = line.p && CreateProcessW(g_python, line.p, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi);
    SetEnvironmentVariableW(L"SNIPLITE_TTS_VOICE", had_voice ? old_voice : NULL);
    SetEnvironmentVariableW(L"SNIPLITE_TTS_RATE", had_rate ? old_rate : NULL);
    SetEnvironmentVariableW(L"SNIPLITE_TTS_PUNCT", had_punct ? old_punct : NULL);
    str_free(&line);
    CloseHandle(rd);
    rd = NULL;
    CloseHandle(nul);
    nul = NULL;
    if (!made) {
        CloseHandle(wr);
        wr = NULL;
        failed = true;
        goto done;
    }
    th = pi.hThread;
    proc = pi.hProcess;
    EnterCriticalSection(&g_lock);
    stopped = g_stop || g_seq != j->seq;
    if (!stopped)
        g_child = proc;
    LeaveCriticalSection(&g_lock);
    if (stopped) {
        CloseHandle(wr);
        wr = NULL;
        TerminateProcess(proc, 1);
        WaitForSingleObject(proc, 2000);
        goto done;
    }
    int bn = WideCharToMultiByte(CP_UTF8, 0, j->text, -1, NULL, 0, NULL, NULL);
    char *utf8 = bn > 1 ? mem_alloc((size_t)bn) : NULL;
    if (utf8) {
        WideCharToMultiByte(CP_UTF8, 0, j->text, -1, utf8, bn, NULL, NULL);
        DWORD total = (DWORD)(bn - 1), wrote = 0, w = 0;
        while (wrote < total && WriteFile(wr, utf8 + wrote, total - wrote, &w, NULL) && w)
            wrote += w;
        mem_free(utf8);
    }
    CloseHandle(wr);
    wr = NULL;
    DWORD waited = WaitForSingleObject(proc, 90000); /* never leave the panel speaking forever */
    if (waited == WAIT_TIMEOUT) {
        TerminateProcess(proc, 1);
        WaitForSingleObject(proc, 2000);
    }
    DWORD code = 1;
    GetExitCodeProcess(proc, &code);
    EnterCriticalSection(&g_lock);
    bool current = g_seq == j->seq;
    if (current)
        g_child = NULL;
    stopped = g_stop || !current;
    LeaveCriticalSection(&g_lock);
    if (stopped)
        goto done;
    if (waited != WAIT_OBJECT_0 || code != 0 || !file_exists(j->mp3)) {
        failed = true;
        goto done;
    }
    wsprintfW(cmd, L"open \"%s\" type mpegvideo alias %s", j->mp3, j->alias);
    mci(cmd);
    opened = true;
    EnterCriticalSection(&g_lock);
    current = g_seq == j->seq;
    if (current) {
        g_playing = true;
        lstrcpyW(g_alias, j->alias);
    }
    stopped = g_stop || !current;
    LeaveCriticalSection(&g_lock);
    if (stopped)
        goto done;
    /* Never use "play ... wait": MCI serializes commands on a device, so a
     * blocking wait would make the "stop" from tts_stop() queue up until the
     * whole clip had finished -- exactly the "stop does nothing" symptom.
     * Start playback asynchronously and poll so a stop acts within ~40 ms. */
    wsprintfW(cmd, L"play %s", j->alias);
    mci(cmd);
    for (;;) {
        EnterCriticalSection(&g_lock);
        stopped = g_stop || g_seq != j->seq;
        LeaveCriticalSection(&g_lock);
        if (stopped)
            break;
        WCHAR mode[32] = {0};
        wsprintfW(cmd, L"status %s mode", j->alias);
        mciSendStringW(cmd, mode, COUNTOF(mode), NULL);
        if (lstrcmpW(mode, L"playing") && lstrcmpW(mode, L"opening") &&
            lstrcmpW(mode, L"seeking"))
            break;
        Sleep(40);
    }
done:
    if (opened) {
        wsprintfW(cmd, L"close %s", j->alias);
        mci(cmd);
    }
    EnterCriticalSection(&g_lock);
    current = g_seq == j->seq;
    if (current)
        g_playing = false;
    LeaveCriticalSection(&g_lock);
    if (rd)
        CloseHandle(rd);
    if (wr)
        CloseHandle(wr);
    if (nul)
        CloseHandle(nul);
    if (th)
        CloseHandle(th);
    if (proc)
        CloseHandle(proc);
    DeleteFileW(j->mp3);
    EnterCriticalSection(&g_lock);
    if (g_seq == j->seq) { /* only the newest job owns the shared flags */
        g_active = false;
        g_child = NULL;
        g_playing = false;
        if (failed && !g_stop)
            g_failed = true;
    }
    LeaveCriticalSection(&g_lock);
    mem_free(j->text);
    mem_free(j);
    return 0;
}

bool tts_speak(const WCHAR *text)
{
    if (!text || !*text)
        return false;
    if (!g_lock_ready) {
        InitializeCriticalSection(&g_lock);
        g_lock_ready = true;
    }
    if (!g_prepared) {
        g_prepared = true;
        g_ok = prepare_paths();
    }
    if (!g_ok)
        return false;
    /* Reload each time so Preferences changes take effect without a restart. */
    {
        Config cfg;
        if (config_load(&cfg)) {
            lstrcpynW(g_voice, cfg.tts_voice, COUNTOF(g_voice));
            lstrcpynW(g_rate, cfg.tts_rate, COUNTOF(g_rate));
            g_punct = cfg.tts_punct;
        } else {
            lstrcpynW(g_voice, L"zh-CN-XiaoxiaoNeural", COUNTOF(g_voice));
            lstrcpynW(g_rate, L"+0%", COUNTOF(g_rate));
            g_punct = true;
        }
    }
    tts_stop();
    EnterCriticalSection(&g_lock);
    if (g_thread && !g_active) { /* the previous worker ended by itself: release its handle */
        CloseHandle(g_thread);
        g_thread = NULL;
    }
    LeaveCriticalSection(&g_lock);
    Job *j = mem_alloc(sizeof *j);
    if (!j)
        return false;
    j->text = wcs_dup(text, -1);
    if (!j->text) {
        mem_free(j);
        return false;
    }
    WCHAR tmp[1024];
    DWORD tn = GetTempPathW(COUNTOF(tmp), tmp);
    if (!tn || tn >= COUNTOF(tmp)) {
        mem_free(j->text);
        mem_free(j);
        return false;
    }
    EnterCriticalSection(&g_lock);
    unsigned seq = ++g_seq; /* a new generation invalidates any old worker still winding down */
    g_stop = false;
    g_failed = false;
    g_playing = false;
    g_active = true;
    g_child = NULL;
    LeaveCriticalSection(&g_lock);
    wsprintfW(j->mp3, L"%ssniplite-tts-%lu-%u.mp3", tmp, GetCurrentProcessId(), seq);
    wsprintfW(j->alias, L"snl%lu%u", GetCurrentProcessId(), seq);
    j->seq = seq;
    DWORD tid = 0;
    g_thread = CreateThread(NULL, 0, worker, j, 0, &tid);
    if (!g_thread) {
        EnterCriticalSection(&g_lock);
        g_active = false;
        g_failed = true;
        LeaveCriticalSection(&g_lock);
        mem_free(j->text);
        mem_free(j);
        return false;
    }
    return true;
}

void tts_stop(void)
{
    if (!g_lock_ready)
        return;
    EnterCriticalSection(&g_lock);
    bool active = g_active;
    if (!active && g_thread) { /* finished by itself: release the handle */
        CloseHandle(g_thread);
        g_thread = NULL;
    }
    g_stop = true;
    HANDLE proc = g_child;
    HANDLE th = g_thread;
    bool playing = g_playing;
    WCHAR alias[64];
    lstrcpyW(alias, g_alias);
    g_active = false;
    g_playing = false;
    g_child = NULL;
    LeaveCriticalSection(&g_lock);
    /* Silence first, before anything else: this is called on the UI thread. */
    if (playing && *alias) {
        WCHAR cmd[128];
        wsprintfW(cmd, L"stop %s", alias);
        mci(cmd);
        wsprintfW(cmd, L"close %s", alias);
        mci(cmd);
    }
    if (proc)
        TerminateProcess(proc, 1);
    if (!active)
        return;
    if (th) {
        /* The worker polls g_stop every 40 ms, so it normally exits in well
         * under 100 ms. Keep this short: a 5 s wait here was what froze the
         * window when stopping. Closing a still-running thread handle is
         * safe, and the generation check keeps the old worker from touching
         * the state of a new utterance. */
        WaitForSingleObject(th, 250);
        CloseHandle(th);
        EnterCriticalSection(&g_lock);
        if (g_thread == th)
            g_thread = NULL;
        LeaveCriticalSection(&g_lock);
    }
}

bool tts_busy(void)
{
    if (!g_lock_ready)
        return false;
    EnterCriticalSection(&g_lock);
    bool active = g_active;
    LeaveCriticalSection(&g_lock);
    return active;
}

bool tts_failed(void)
{
    if (!g_lock_ready)
        return false;
    EnterCriticalSection(&g_lock);
    bool failed = g_failed;
    LeaveCriticalSection(&g_lock);
    return failed;
}

void tts_release(void)
{
    tts_stop();
}
