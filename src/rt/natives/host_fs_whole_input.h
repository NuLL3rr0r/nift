#pragma once
// Whole-file input wrapper used by budgeted read helpers. FreeBSD regular-file
// reads use one validated POSIX descriptor; other inputs keep std::ifstream
// semantics for blocking and error behavior.
#include <cerrno>
#include <filesystem>
#include <fstream>
#include <string>
#include <string_view>
#include <sys/stat.h>

#ifdef __FreeBSD__
#include <fcntl.h>
#include <unistd.h>
#else
#include <ios>
#endif

namespace nift::rt::natives {
namespace fs = std::filesystem;

#ifdef __FreeBSD__
// POSIX whole-file reads use one validated descriptor for regular files;
// FreeBSD parallel renders have intermittently observed std::ifstream return
// an empty stream. Special files keep the stream path for blocking/error
// semantics.
class WholeInput {
public:
    WholeInput() = default;
    ~WholeInput() { if (fd_ >= 0) ::close(fd_); }
    WholeInput(const WholeInput&) = delete;
    WholeInput& operator=(const WholeInput&) = delete;
    bool open(const fs::path& path) {
        struct stat pre{};
        if (::stat(path.c_str(), &pre) == 0 && S_ISREG(pre.st_mode)) {
            int fd;
            do fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY);
            while (fd < 0 && errno == EINTR);
            if (fd >= 0) {
                struct stat st{};
                int inspected;
                do inspected = ::fstat(fd, &st);
                while (inspected < 0 && errno == EINTR);
                if (inspected == 0 && S_ISREG(st.st_mode)) {
                    fd_ = fd;
                    return true;
                }
                ::close(fd);
            }
        }
        file_.open(path, std::ios::binary);
        return bool(file_);
    }
    explicit operator bool() const { return fd_ >= 0 ? (!bad_ && !eof_) : bool(file_); }
    bool bad() const { return fd_ >= 0 ? bad_ : file_.bad(); }
    std::streamsize gcount() const { return fd_ >= 0 ? gcount_ : file_.gcount(); }
    void read(char* destination, std::streamsize count) {
        if (fd_ < 0) { file_.read(destination, count); return; }
        gcount_ = 0;
        while (gcount_ < count) {
            const ssize_t got = ::read(fd_, destination + gcount_,
                                       static_cast<std::size_t>(count - gcount_));
            if (got < 0 && errno == EINTR) continue;
            if (got < 0) { bad_ = true; return; }
            if (got == 0) { eof_ = true; return; }
            gcount_ += static_cast<std::streamsize>(got);
        }
    }
    void readsome(char* destination, std::streamsize count) {
        if (fd_ < 0) { file_.readsome(destination, count); return; }
        gcount_ = 0;
        for (;;) {
            const ssize_t got = ::read(fd_, destination, static_cast<std::size_t>(count));
            if (got < 0 && errno == EINTR) continue;
            if (got < 0) { bad_ = true; return; }
            if (got == 0) { eof_ = true; return; }
            gcount_ = static_cast<std::streamsize>(got);
            return;
        }
    }
private:
    int fd_ = -1;
    std::ifstream file_;
    bool bad_ = false;
    bool eof_ = false;
    std::streamsize gcount_ = 0;
};
#else
class WholeInput {
public:
    bool open(const fs::path& path) { file_.open(path, std::ios::binary); return bool(file_); }
    explicit operator bool() const { return bool(file_); }
    bool bad() const { return file_.bad(); }
    std::streamsize gcount() const { return file_.gcount(); }
    void read(char* destination, std::streamsize count) { file_.read(destination, count); }
    void readsome(char* destination, std::streamsize count) { file_.readsome(destination, count); }
private:
    std::ifstream file_;
};
#endif

} // namespace nift::rt::natives
