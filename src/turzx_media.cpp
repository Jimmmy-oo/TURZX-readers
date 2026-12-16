// Build x64 with build_media.cmd. Only read Windows media sessions, never control playback.
#define NOMINMAX
#include <windows.h>
#include <mmdeviceapi.h>
#include <audiopolicy.h>
#include <tlhelp32.h>
#include <vector>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Media.Control.h>
#include <winrt/Windows.Storage.Streams.h>
#include <chrono>
#include <algorithm>
#include <cwctype>
#include <string>
using namespace winrt;
using namespace Windows::Media;
using namespace Windows::Media::Control;
using namespace Windows::Foundation;
using namespace Windows::Storage::Streams;
using namespace std::chrono_literals;
using Manager=GlobalSystemMediaTransportControlsSessionManager;
using Session=GlobalSystemMediaTransportControlsSession;
using Status=GlobalSystemMediaTransportControlsSessionPlaybackStatus;
using Props=GlobalSystemMediaTransportControlsSessionMediaProperties;
#define EXPORT extern "C" __declspec(dllexport)

struct Info {
    wchar_t app[384], title[384], artist[384], album[384];
    double position, duration, rate, age;
    int playing;
};
struct Client {
    Manager manager{nullptr};
    Props props{nullptr};
};
template<class Op> auto bounded(Op const& op) {
    if(op.wait_for(1200ms)!=AsyncStatus::Completed) {
        op.Cancel();
        throw hresult_error(E_ABORT);
    }
    return op.GetResults();
}
EXPORT Client* media_open() noexcept {
    try { init_apartment(apartment_type::multi_threaded); }
    catch (...) { return nullptr; }
    try {
        auto c = std::make_unique<Client>();
        c->manager = bounded(Manager::RequestAsync());
        return c.release();
    } catch (...) { uninit_apartment(); return nullptr; }
}
EXPORT void media_close(Client* c) noexcept {
    if (c) { delete c; uninit_apartment(); }
}
static int rank_session(Session const& s) {
    auto info=s.GetPlaybackInfo();
    if(!info) return 0;
    auto state=info.PlaybackStatus();
    if(state!=Status::Playing && state!=Status::Paused) return 0;
    std::wstring id(s.SourceAppUserModelId());
    std::transform(id.begin(), id.end(), id.begin(), [](wchar_t c){return std::towlower(c);});
    bool known=false;
    for(auto tag:{L"cloudmusic",L"netease",L"kwmusic",L"kuwo",L"qqmusic",L"kugou",L"lx-music",
                  L"spotify",L"applemusic",L"foobar2000",L"musicbee",L"aimp",L"groovemusic"}) {
        if(id.find(tag)!=std::wstring::npos) {known=true;break;}
    }
    auto type=info.PlaybackType();
    if(!known && (!type || type.Value()!=MediaPlaybackType::Music)) return 0;
    return (state==Status::Playing ? 4:1)+(known?1:0);
}
EXPORT int media_read(Client* c,Info* out) noexcept {
    try {
        auto chosen=c->manager.GetCurrentSession();
        int rank=0;
        if(chosen) try { rank=rank_session(chosen); } catch(...) {}
        if(rank<5) for(auto const& s:c->manager.GetSessions()) {
            try { int v=rank_session(s); if(v>rank){chosen=s; rank=v;} } catch(...) {}
        }
        c->props=nullptr;
        if(!rank) return 0;
        c->props=bounded(chosen.TryGetMediaPropertiesAsync());
        if(!c->props || c->props.Title().empty()) return 0;
        wcsncpy_s(out->app,chosen.SourceAppUserModelId().c_str(),_TRUNCATE);
        wcsncpy_s(out->title,c->props.Title().c_str(),_TRUNCATE);
        wcsncpy_s(out->artist,c->props.Artist().c_str(),_TRUNCATE);
        wcsncpy_s(out->album,c->props.AlbumTitle().c_str(),_TRUNCATE);
        auto pb=chosen.GetPlaybackInfo();
        out->playing=pb.PlaybackStatus()==Status::Playing;
        auto rate=pb.PlaybackRate();
        out->rate=rate?rate.Value():1.;
        auto t=chosen.GetTimelineProperties();
        if(t){
            out->position=std::chrono::duration<double>(t.Position()-t.StartTime()).count();
            out->duration=std::chrono::duration<double>(t.EndTime()-t.StartTime()).count();
            out->age=std::chrono::duration<double>(winrt::clock::now()-t.LastUpdatedTime()).count();
        }
        return 1;
    } catch(...) { return -1; }
}
EXPORT unsigned media_cover(Client* c, uint8_t* dest, unsigned capacity) noexcept {
    try {
        if(!c->props || !c->props.Thumbnail()) return 0;
        auto stream=bounded(c->props.Thumbnail().OpenReadAsync());
        auto n=stream.Size();
        if(!n || n>capacity) return 0;
        auto buf=bounded(stream.ReadAsync(Buffer((uint32_t)n),(uint32_t)n,InputStreamOptions::None));
        if(buf.Length()!=n) return 0;
        memcpy(dest,buf.data(),(size_t)n);
        return (unsigned)n;
    }catch(...) { return 0; }
}

// Some legacy clients expose a track in their window title but no SMTC.
// Only consult titles belonging to a supported, active audio process.

struct WindowTrack {
    Info* info;
    std::vector<DWORD> pids;
    size_t best{};
};
static BOOL CALLBACK title_window(HWND hwnd, LPARAM param) noexcept {
    auto& w=*reinterpret_cast<WindowTrack*>(param);
    DWORD pid=0;
    GetWindowThreadProcessId(hwnd,&pid);
    if(std::find(w.pids.begin(),w.pids.end(),pid)==w.pids.end()) return TRUE;
    wchar_t title[384]{};
    int n=GetWindowTextW(hwnd,title,384);
    if(n<4 || !wcsstr(title,L" - ") || (size_t)n<=w.best) return TRUE;
    w.best=n;
    wcscpy_s(w.info->title,title);
    return TRUE;
}
EXPORT int legacy_read(Info* out) noexcept {
    try {
        com_ptr<IMMDeviceEnumerator> e;
        check_hresult(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_ALL,IID_PPV_ARGS(e.put())));
        com_ptr<IMMDevice> dev;
        check_hresult(e->GetDefaultAudioEndpoint(eRender,eMultimedia,dev.put()));
        com_ptr<IAudioSessionManager2> m;
        check_hresult(dev->Activate(__uuidof(IAudioSessionManager2),CLSCTX_ALL,nullptr,m.put_void()));
        com_ptr<IAudioSessionEnumerator> list;
        check_hresult(m->GetSessionEnumerator(list.put()));
        int count=0;
        check_hresult(list->GetCount(&count));
        for(int i=0;i<count;++i){
            com_ptr<IAudioSessionControl> c;
            AudioSessionState state;
            if(FAILED(list->GetSession(i,c.put())) || FAILED(c->GetState(&state)) ||
               state!=AudioSessionStateActive) continue;
            DWORD pid=0;
            if(FAILED(c.as<IAudioSessionControl2>()->GetProcessId(&pid)) || !pid) continue;
            handle proc{OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid)};
            if(!proc) continue;
            wchar_t name[1024]; DWORD size=1024;
            if(!QueryFullProcessImageNameW(proc.get(),0,name,&size)) continue;
            auto exe=wcsrchr(name,L'\\');
            if(!exe) continue;
            ++exe;
            const wchar_t* family=nullptr;
            if(!_wcsicmp(exe,L"kwmusic.exe") || !_wcsicmp(exe,L"kuwo.exe") ||
               !_wcsicmp(exe,L"kwservice.exe") || !_wcsicmp(exe,L"kwmusicservice.exe")) family=L"kwmusic.exe";
            else if(!_wcsicmp(exe,L"cloudmusic.exe")) family=L"cloudmusic.exe";
            else if(!_wcsicmp(exe,L"QQMusic.exe")) family=L"qqmusic.exe";
            else if(!_wcsicmp(exe,L"KuGou.exe")) family=L"kugou.exe";
            if(!family) continue;
            WindowTrack w{out,{pid}};
            handle snapshot{CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS,0)};
            PROCESSENTRY32W entry{sizeof(entry)};
            if(snapshot && Process32FirstW(snapshot.get(),&entry)) do {
                if(!_wcsicmp(entry.szExeFile,family)) w.pids.push_back(entry.th32ProcessID);
            } while(Process32NextW(snapshot.get(),&entry));
            EnumWindows(title_window,reinterpret_cast<LPARAM>(&w));
            if(!w.best) continue;
            wcscpy_s(out->app,family);
            out->playing=1;
            out->rate=1.;
            return 1;
        }
    }catch(...){}
    return 0;
}
