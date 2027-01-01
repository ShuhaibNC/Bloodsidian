/* The UI owns one request at a time. The worker never calls back into Blood.
 * Dropping a request detaches its reply, including on a change of vault. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdatomic.h>

#define LIMIT (512 * 1024)
typedef struct {
    atomic_int refs, done, dropped;
    int port, status;
    char auth[2080];
    char *body;
    size_t size, used;
    uint8_t reply[LIMIT + 1];
} Chat;

static Chat *current;
static atomic_int workers;

static void release(Chat *job) {
    if (atomic_fetch_sub(&job->refs, 1) == 1) {
        free(job->body);
        free(job);
    }
}

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winhttp.h>

static int post(Chat *job) {
    int result = -1;
    HINTERNET conn = NULL, req = NULL;
    HINTERNET session = WinHttpOpen(L"Bloodsidian", WINHTTP_ACCESS_TYPE_NO_PROXY,
                                    WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!session) return -1;
    if (!WinHttpSetTimeouts(session, 5000, 5000, 10000, 120000)) goto out;
    conn = WinHttpConnect(session, job->port ? L"127.0.0.1" : L"api.x.ai",
                          job->port ? (INTERNET_PORT)job->port : 443, 0);
    if (!conn) goto out;
    req = WinHttpOpenRequest(conn, L"POST", job->port ? L"/v1/chat/completions" : L"/v1/responses",
                             NULL, NULL, NULL, job->port ? 0 : WINHTTP_FLAG_SECURE);
    if (!req) goto out;
    DWORD policy = WINHTTP_OPTION_REDIRECT_POLICY_NEVER;
    WCHAR auth[2080];
    if (!WinHttpSetOption(req, WINHTTP_OPTION_REDIRECT_POLICY, &policy, sizeof(policy)) ||
        !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, job->auth, -1, auth, 2080) ||
        !WinHttpAddRequestHeaders(req, auth, -1L, WINHTTP_ADDREQ_FLAG_ADD) ||
        atomic_load(&job->dropped) ||
        !WinHttpSendRequest(req, L"Content-Type: application/json", -1L, job->body,
                            (DWORD)job->size, (DWORD)job->size, 0) ||
        !WinHttpReceiveResponse(req, NULL)) goto out;
    DWORD code, len = sizeof(code);
    if (!WinHttpQueryHeaders(req, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                             NULL, &code, &len, NULL)) goto out;
    if (code != 200) { result = (int)code; goto out; }
    ULONGLONG start = GetTickCount64();
    while (!atomic_load(&job->dropped) && GetTickCount64() - start < 120000) {
        DWORD n = 0;
        if (!WinHttpReadData(req, job->reply + job->used, (DWORD)(sizeof(job->reply) - job->used), &n)) break;
        if (!n) { result = 200; break; }
        job->used += n;
        if (job->used > LIMIT) { result = -2; break; }
    }
out:
    if (req) WinHttpCloseHandle(req);
    if (conn) WinHttpCloseHandle(conn);
    WinHttpCloseHandle(session);
    return result;
}
#else
#include <curl/curl.h>
#include <pthread.h>

static size_t receive(char *data, size_t size, size_t count, void *ctx) {
    Chat *job = ctx;
    size_t n = size * count;
    if (n > LIMIT - job->used) { job->status = -2; return 0; }
    memcpy(job->reply + job->used, data, n);
    job->used += n;
    return n;
}

static int stopped(void *ctx, curl_off_t a, curl_off_t b, curl_off_t c, curl_off_t d) {
    (void)a; (void)b; (void)c; (void)d;
    return atomic_load(&((Chat *)ctx)->dropped);
}

static int post(Chat *job) {
    char local[80];
    snprintf(local, sizeof(local), "http://127.0.0.1:%d/v1/chat/completions", job->port);
    CURL *curl = curl_easy_init();
    if (!curl) return -1;
    long code = -1;
    struct curl_slist *headers = curl_slist_append(NULL, job->auth);
    if (!headers) goto out;
    struct curl_slist *both = curl_slist_append(headers, "Content-Type: application/json");
    if (!both) goto out;
    headers = both;
#define SET(key, value) if (curl_easy_setopt(curl, CURLOPT_##key, value) != CURLE_OK) goto out
    SET(URL, job->port ? local : "https://api.x.ai/v1/responses");
    SET(PROXY, "");
    SET(FOLLOWLOCATION, 0L);
    SET(NOSIGNAL, 1L);
    SET(CONNECTTIMEOUT, 5L);
    SET(TIMEOUT, 120L);
    SET(HTTPHEADER, headers);
    SET(POSTFIELDSIZE, (long)job->size);
    SET(POSTFIELDS, job->body);
    SET(WRITEFUNCTION, receive);
    SET(WRITEDATA, job);
    SET(XFERINFOFUNCTION, stopped);
    SET(XFERINFODATA, job);
    SET(NOPROGRESS, 0L);
#undef SET
    if (!atomic_load(&job->dropped) && curl_easy_perform(curl) == CURLE_OK)
        curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &code);
    else if (job->status == -2) code = -2;
out:
    curl_easy_cleanup(curl);
    curl_slist_free_all(headers);
    return code > 0 ? (int)code : (code == -2 ? -2 : -1);
}
#endif

#ifdef _WIN32
static DWORD WINAPI run(void *ctx) {
#else
static void *run(void *ctx) {
#endif
    Chat *job = ctx;
    job->status = post(job);
    atomic_store(&job->done, 1);
    atomic_fetch_sub(&workers, 1);
    release(job);
    return 0;
}

void bv_chat_drop(void) {
    if (!current) return;
    atomic_store(&current->dropped, 1);
    release(current);
    current = NULL;
}

/* Port zero is reserved for xAI. The caller never supplies a hostname or URL. */
int32_t bv_chat_start(int32_t port, const uint8_t *key, size_t k, const uint8_t *body, size_t n) {
    if (current || atomic_load(&workers) >= 3) return -3;
    if (port < 0 || port > 65535 || !n || n > LIMIT || !k || k > 2048) return -4;
    for (size_t i = 0; i < k; ++i) if (key[i] < 33 || key[i] > 126) return -4;
    Chat *job = calloc(1, sizeof(*job));
    if (!job) return -1;
    job->body = malloc(n);
    if (!job->body) { free(job); return -1; }
    memcpy(job->body, body, n);
    job->size = n;
    job->port = port;
    snprintf(job->auth, sizeof(job->auth), "Authorization: Bearer %.*s", (int)k, (const char *)key);
    atomic_init(&job->refs, 2);
    atomic_init(&job->done, 0);
    atomic_init(&job->dropped, 0);
    atomic_fetch_add(&workers, 1);
#ifdef _WIN32
    HANDLE thread = CreateThread(NULL, 0, run, job, 0, NULL);
    if (thread) { CloseHandle(thread); current = job; return 0; }
#else
    static int initialized;
    if (!initialized) initialized = curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK;
    pthread_t thread;
    if (initialized && pthread_create(&thread, NULL, run, job) == 0) {
        pthread_detach(thread);
        current = job;
        return 0;
    }
#endif
    atomic_fetch_sub(&workers, 1);
    free(job->body);
    free(job);
    return -1;
}

int32_t bv_chat_status(void) {
    if (!current) return -1;
    return atomic_load(&current->done) ? current->status : 0;
}

uint64_t bv_chat_read(uint8_t *out, size_t cap) {
    if (bv_chat_status() != 200 || cap < current->used) return 0;
    memcpy(out, current->reply, current->used);
    return current->used;
}
