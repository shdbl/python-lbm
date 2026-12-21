#pragma once

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <exception>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <type_traits>
#include <vector>

#if defined(__x86_64__) || defined(_M_X64) || defined(__i386__) || defined(_M_IX86)
#include <immintrin.h>
#endif

namespace python_lbm {

constexpr int AUTO_THREAD_CAP = 8;

inline void cpu_pause() {
#if defined(__x86_64__) || defined(_M_X64) || defined(__i386__) || defined(_M_IX86)
    _mm_pause();
#else
    std::this_thread::yield();
#endif
}

inline int resolve_nthreads(int requested) {
    if (requested > 0) return requested;
    unsigned hw = std::thread::hardware_concurrency();
    int n = hw > 0 ? static_cast<int>(hw) : 1;
    return std::max(1, std::min(AUTO_THREAD_CAP, n));
}

class ThreadPool {
public:
    explicit ThreadPool(int nthreads) : nthreads_(std::max(1, nthreads)) {
        if (nthreads_ > 1) {
            int nworkers = nthreads_ - 1;
            workers_.reserve(static_cast<size_t>(nworkers));
            try {
                for (int w = 0; w < nworkers; ++w) {
                    workers_.emplace_back(&ThreadPool::worker_loop, this, w + 1);
                }
            } catch (...) {
                stop_and_join();
                throw;
            }
        }
    }

    ~ThreadPool() { stop_and_join(); }

private:
    void stop_and_join() {
        if (!workers_.empty()) {
            {
                std::lock_guard<std::mutex> lk(mtx_);
                stop_.store(true, std::memory_order_release);
                gen_.fetch_add(1, std::memory_order_release);
            }
            cv_.notify_all();
            for (auto& t : workers_) {
                if (t.joinable()) t.join();
            }
        }
    }

public:
    ThreadPool(const ThreadPool&) = delete;
    ThreadPool& operator=(const ThreadPool&) = delete;

    int nthreads() const { return nthreads_; }

    // Calls are serialized by the caller: one parallel_for at a time per pool,
    // and the pool must outlive the call.  Task publication uses atomic
    // pointers plus release/acquire generation handoff; workers never read a
    // non-atomic task pointer.
    template <typename Fn>
    void parallel_for(Fn&& fn) {
        if (nthreads_ <= 1) {
            fn(0);
            return;
        }
        task_fn_.store(static_cast<void*>(&fn), std::memory_order_relaxed);
        task_invoke_.store([](void* p, int tid) {
            (*static_cast<std::remove_reference_t<Fn>*>(p))(tid);
        }, std::memory_order_release);
        done_count_.store(0, std::memory_order_relaxed);
        bool need_notify = false;
        {
            std::lock_guard<std::mutex> lk(mtx_);
            gen_.fetch_add(1, std::memory_order_release);
            need_notify = (sleeping_count_ > 0);
        }
        if (need_notify) {
            cv_.notify_all();
        }

        std::exception_ptr main_error;
        try {
            fn(0);
        } catch (...) {
            main_error = std::current_exception();
        }

        const int nworkers = nthreads_ - 1;
        int spins = 0;
        while (done_count_.load(std::memory_order_acquire) < nworkers) {
            if (spins < 4096) {
                cpu_pause();
                ++spins;
            } else {
                std::this_thread::yield();
            }
        }
        task_fn_.store(nullptr, std::memory_order_relaxed);
        task_invoke_.store(nullptr, std::memory_order_release);
        std::exception_ptr worker_error;
        if (task_failed_.load(std::memory_order_acquire)) {
            std::lock_guard<std::mutex> lk(error_mtx_);
            worker_error = task_error_;
            task_error_ = nullptr;
            task_failed_.store(false, std::memory_order_release);
        }
        if (main_error) std::rethrow_exception(main_error);
        if (worker_error) std::rethrow_exception(worker_error);
    }

private:
    using TaskInvoke = void (*)(void*, int);

    void worker_loop(int tid) {
        uint64_t seen_gen = 0;
        while (true) {
            uint64_t cur_gen = gen_.load(std::memory_order_acquire);
            if (cur_gen == seen_gen) {
                for (int spin = 0; spin < 4096; ++spin) {
                    cpu_pause();
                    cur_gen = gen_.load(std::memory_order_acquire);
                    if (cur_gen != seen_gen) break;
                }
            }
            if (cur_gen == seen_gen) {
                std::unique_lock<std::mutex> lk(mtx_);
                ++sleeping_count_;
                cv_.wait(lk, [&] {
                    return gen_.load(std::memory_order_acquire) != seen_gen ||
                           stop_.load(std::memory_order_acquire);
                });
                --sleeping_count_;
                if (stop_.load(std::memory_order_acquire)) return;
                cur_gen = gen_.load(std::memory_order_acquire);
                if (cur_gen == seen_gen) continue;
            }
            seen_gen = cur_gen;
            if (stop_.load(std::memory_order_acquire)) {
                return;
            }
            TaskInvoke invoke = task_invoke_.load(std::memory_order_acquire);
            void* task = task_fn_.load(std::memory_order_acquire);
            if (invoke == nullptr || task == nullptr) {
                {
                    std::lock_guard<std::mutex> lk(error_mtx_);
                    if (!task_error_) {
                        task_error_ = std::make_exception_ptr(
                            std::runtime_error("ThreadPool worker observed an unpublished task"));
                    }
                    task_failed_.store(true, std::memory_order_release);
                }
            } else {
                try {
                    invoke(task, tid);
                } catch (...) {
                    std::lock_guard<std::mutex> lk(error_mtx_);
                    if (!task_error_) task_error_ = std::current_exception();
                    task_failed_.store(true, std::memory_order_release);
                }
            }
            done_count_.fetch_add(1, std::memory_order_release);
        }
    }

    int nthreads_;
    std::vector<std::thread> workers_;
    std::mutex mtx_;
    std::condition_variable cv_;
    int sleeping_count_ = 0;
    std::atomic<bool> stop_{false};
    alignas(64) std::atomic<uint64_t> gen_{0};
    alignas(64) std::atomic<int> done_count_{0};
    std::atomic<void*> task_fn_{nullptr};
    std::atomic<TaskInvoke> task_invoke_{nullptr};
    std::mutex error_mtx_;
    std::exception_ptr task_error_;
    std::atomic<bool> task_failed_{false};
};

}  // namespace python_lbm
