#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include "pocketfft_hdronly.h"
#include "thread_pool.hpp"

#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <unordered_map>
#include <vector>

#if defined(__x86_64__) || defined(_M_X64) || defined(__i386__) || defined(_M_IX86)
#include <immintrin.h>
#endif

namespace nb = nanobind;
using cdouble = std::complex<double>;

namespace {

using python_lbm::ThreadPool;
using python_lbm::resolve_nthreads;

constexpr int NLAT = 64;
constexpr int NLON = 128;
constexpr int NFREQ = 65;   // NLON / 2 + 1
constexpr int NLEV = 20;
constexpr int MMAX = 43;    // m = 0..42
constexpr int NGRID = NLAT * NLON;          // 8192
constexpr int NGRID3D = NLEV * NGRID;       // 163840
constexpr int NMODE = (43 * 44) / 2;        // 946 spectral modes (m=0..42, n=m..42)

template <typename T>
const T* check_arr(const nb::ndarray<T, nb::c_contig, nb::device::cpu>& arr,
                   std::initializer_list<size_t> expected, const char* name) {
    if (arr.ndim() != expected.size()) {
        throw std::invalid_argument(std::string(name) + ": unexpected ndim");
    }
    size_t i = 0;
    for (size_t exp_dim : expected) {
        if (arr.shape(i) != exp_dim) {
            throw std::invalid_argument(std::string(name) + ": unexpected shape");
        }
        ++i;
    }
    return arr.data();
}

struct SpecSoA {
    std::vector<double> re;
    std::vector<double> im;
    void resize(size_t n) { re.resize(n); im.resize(n); }
};

struct DtCacheEntry {
    std::vector<double> solve;     // 43 * 20 * 20
    std::vector<double> diff[4];   // each 20 * 20
    std::vector<double> one_d;     // 20 * 43 (row=k, col=n)
    std::vector<double> one_t;     // 20 * 43
    std::vector<double> two_z;     // 20 * 43
    std::vector<double> two_t;     // 20 * 43
    std::vector<double> two_q;     // 20 * 43
};

class NativeStepper {
public:
    // Constants from vertical.py / constants.py (per-experiment profile)
    double CP, G, EPSVT, TFIL, ER;
    bool OTPDIF, OQPDIF, OFRICH;
    double DS[NLEV], HALF[NLEV + 1], SIG[NLEV], SIGDIFF[NLEV];
    double ATF[NLEV], BTF[NLEV], ALPHA[NLEV], BETA[NLEV], SKAPPA[NLEV];
    double WW[NLEV * NLEV];

    // Basic state & dynamics precomputed arrays
    std::vector<double> bp;        // 64 * 128
    std::vector<double> logp;      // 64 * 128
    std::vector<double> bt;        // 20 * 64 * 128
    std::vector<double> bq;        // 20 * 64 * 128
    std::vector<double> bu;        // 20 * 64 * 128
    std::vector<double> bv;        // 20 * 64 * 128
    std::vector<double> bx;        // 64 * 128
    std::vector<double> by;        // 64 * 128
    std::vector<double> bd;        // 20 * 64 * 128
    std::vector<double> absolute;  // 20 * 64 * 128
    std::vector<double> tv_basic;  // 20 * 64 * 128
    std::vector<double> tvbar;     // 20 * 64 * 128
    std::vector<double> btbar;     // 20 * 64 * 128
    std::vector<double> bf_adv;    // 20 * 64 * 128
    std::vector<double> bf_integral;    // 20 * 64 * 128
    std::vector<double> bf_sigma_dot;   // 21 * 64 * 128
    std::vector<double> bf_omega_factor;// 20 * 64 * 128
    double k_skappa[NLEV];         // CP * SKAPPA
    double gg[NLEV];               // 20
    double tmtx[NLEV * NLEV];      // 20 * 20
    double whmtx[NLEV * NLEV];     // 20 * 20
    double gcmtx[NLEV * NLEV];     // 20 * 20

    // Dissipation rates
    std::vector<double> rate_z, rate_d, rate_t, rate_q;
    std::vector<double> diffusion[4];
    double lap[MMAX];

    // Spectral operators
    double weights[NLAT];
    // For each m, basis_real_T[m] has shape (nl, 64) for contiguous dot products in synthesis/gradient!
    std::vector<double> basis_real[MMAX];   // 64 * nl
    std::vector<double> basis_real_T[MMAX]; // nl * 64
    std::vector<double> dx_imag[MMAX];      // 64 * nl
    std::vector<double> dy_real[MMAX];      // 64 * nl
    std::vector<double> dx_imag_T[MMAX];    // nl * 64
    std::vector<double> dy_real_T[MMAX];    // nl * 64
    // Pre-weighted basis/dx/dy for analysis: w_basis[m] = weights[lat] * basis_real[m] (64 * nl)
    // and w_dx_imag[m], w_dy_real[m]
    std::vector<double> w_basis[MMAX];
    std::vector<double> w_dx_imag[MMAX];
    std::vector<double> w_dy_real[MMAX];
    std::vector<double> eigen_m[MMAX];
    std::vector<double> inv_eigen_m[MMAX];
    int m_offset[MMAX + 1];

    // Forcing (optional)
    bool has_fv = false, has_fd = false, has_ft = false, has_fp = false, has_fq = false;
    std::vector<double> fv, fd, ft, fp, fq;
    SpecSoA fv_spec, fd_spec;

    // Cache by dt
    std::unordered_map<double, DtCacheEntry> dt_cache;

    // Thread pool & static load-balanced m-mode partitions
    int nthreads_;
    ThreadPool pool_;
    std::vector<std::vector<int>> m_buckets_;

    // Preallocated scratch buffers
    std::vector<double> rfft_in;      // up to 100 * 64 * 128
    std::vector<cdouble> rfft_out;    // up to 100 * 64 * 65
    SpecSoA spec_buf[10];             // each 20 * NMODE
    SpecSoA spec_1l;                  // 1 * NMODE
    SpecSoA nmd_a, nmd_b;             // NMDCOR scratch spectra (20 * NMODE each)

    // Grid scratch buffers
    std::vector<double> g_z, g_d, g_du, g_dv, g_ke, g_heat, g_moist, g_tv;
    std::vector<double> g_tfx, g_tfy, g_qfx, g_qfy, g_ttmp, g_qtmp;
    std::vector<double> g_u_new, g_v_new, g_t_new, g_q_new, g_omega;
    std::vector<double> g_p_new; // 64 * 128
    std::vector<double> g_px, g_py, g_pi; // 64 * 128
    std::vector<double> g_adv; // 20 * 64 * 128
    std::vector<double> g_integ, g_sd, g_omega_fac;
    std::vector<double> g_tmp3d, g_tmp3d_2;
    std::vector<double> g_sd_tmp; // 19 * 64 * 128
    std::vector<double> g_tmp2d; // 64 * 128

    // State & accumulation buffers for run_segment
    std::vector<double> cur_u, cur_v, cur_t, cur_p, cur_q;
    std::vector<double> prev_u, prev_v, prev_t, prev_p, prev_q;
    std::vector<double> sum_u, sum_v, sum_t, sum_p, sum_q, sum_w, sum_bu, sum_bv;

    NativeStepper(
        double cp, double g, double epsvt, double tfil,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> ds,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> half,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> sig,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> sigdiff,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> atf,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> btf,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> alpha,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> beta,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> skappa,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> ww,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bp_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> logp_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bt_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bq_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bu_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bv_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bx_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> by_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bd_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> abs_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> tv_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> tvbar_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> btbar_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bf_sd_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bf_of_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> gg_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> tmtx_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> whmtx_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> gcmtx_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> rz_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> rd_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> rt_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> rq_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> diff_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> weights_arr,
        std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>> basis_list,
        std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>> dx_imag_list,
        std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>> dy_real_list,
        int requested_threads = 0,
        double er = 6370000.0,
        bool otpdif = false,
        bool oqpdif = false,
        bool ofrich = false
    ) : CP(cp), G(g), EPSVT(epsvt), TFIL(tfil), ER(er),
        OTPDIF(otpdif), OQPDIF(oqpdif), OFRICH(ofrich),
        nthreads_(resolve_nthreads(requested_threads)),
        pool_(nthreads_) {
        // Precompute static load-balanced m-buckets by nl = MMAX - m (greedy LPT)
        m_buckets_.resize(static_cast<size_t>(nthreads_));
        std::vector<int> bucket_load(static_cast<size_t>(nthreads_), 0);
        for (int m = 0; m < MMAX; ++m) {
            int best_tid = 0;
            for (int t = 1; t < nthreads_; ++t) {
                if (bucket_load[t] < bucket_load[best_tid]) {
                    best_tid = t;
                }
            }
            m_buckets_[best_tid].push_back(m);
            bucket_load[best_tid] += (MMAX - m);
        }
        std::memcpy(DS, check_arr(ds, {NLEV}, "ds"), sizeof(DS));
        std::memcpy(HALF, check_arr(half, {NLEV + 1}, "half"), sizeof(HALF));
        std::memcpy(SIG, check_arr(sig, {NLEV}, "sig"), sizeof(SIG));
        std::memcpy(SIGDIFF, check_arr(sigdiff, {NLEV}, "sigdiff"), sizeof(SIGDIFF));
        std::memcpy(ATF, check_arr(atf, {NLEV}, "atf"), sizeof(ATF));
        std::memcpy(BTF, check_arr(btf, {NLEV}, "btf"), sizeof(BTF));
        std::memcpy(ALPHA, check_arr(alpha, {NLEV}, "alpha"), sizeof(ALPHA));
        std::memcpy(BETA, check_arr(beta, {NLEV}, "beta"), sizeof(BETA));
        std::memcpy(SKAPPA, check_arr(skappa, {NLEV}, "skappa"), sizeof(SKAPPA));
        std::memcpy(WW, check_arr(ww, {NLEV, NLEV}, "ww"), sizeof(WW));
        for (int k = 0; k < NLEV; ++k) k_skappa[k] = CP * SKAPPA[k];

        auto copy_vec = [](std::vector<double>& dst, const double* src, size_t n) {
            dst.assign(src, src + n);
        };
        copy_vec(bp, check_arr(bp_arr, {NLAT, NLON}, "bp"), NGRID);
        copy_vec(logp, check_arr(logp_arr, {NLAT, NLON}, "logp"), NGRID);
        copy_vec(bt, check_arr(bt_arr, {NLEV, NLAT, NLON}, "bt"), NGRID3D);
        copy_vec(bq, check_arr(bq_arr, {NLEV, NLAT, NLON}, "bq"), NGRID3D);
        copy_vec(bu, check_arr(bu_arr, {NLEV, NLAT, NLON}, "bu"), NGRID3D);
        copy_vec(bv, check_arr(bv_arr, {NLEV, NLAT, NLON}, "bv"), NGRID3D);
        copy_vec(bx, check_arr(bx_arr, {NLAT, NLON}, "bx"), NGRID);
        copy_vec(by, check_arr(by_arr, {NLAT, NLON}, "by"), NGRID);
        copy_vec(bd, check_arr(bd_arr, {NLEV, NLAT, NLON}, "bd"), NGRID3D);
        copy_vec(absolute, check_arr(abs_arr, {NLEV, NLAT, NLON}, "absolute"), NGRID3D);
        copy_vec(tv_basic, check_arr(tv_arr, {NLEV, NLAT, NLON}, "tv_basic"), NGRID3D);
        copy_vec(tvbar, check_arr(tvbar_arr, {NLEV, NLAT, NLON}, "tvbar"), NGRID3D);
        copy_vec(btbar, check_arr(btbar_arr, {NLEV, NLAT, NLON}, "btbar"), NGRID3D);
        copy_vec(bf_sigma_dot, check_arr(bf_sd_arr, {NLEV + 1, NLAT, NLON}, "bf_sd"), (NLEV + 1) * NGRID);
        copy_vec(bf_omega_factor, check_arr(bf_of_arr, {NLEV, NLAT, NLON}, "bf_of"), NGRID3D);

        // Compute bf_adv and bf_integral from bd, bu, bv, bx, by
        bf_adv.resize(NGRID3D);
        bf_integral.resize(NGRID3D);
        for (int k = 0; k < NLEV; ++k) {
            for (int i = 0; i < NGRID; ++i) {
                int idx = k * NGRID + i;
                bf_adv[idx] = bu[idx] * bx[i] + bv[idx] * by[i];
            }
        }
        for (int i = 0; i < NGRID; ++i) {
            double acc = 0.0;
            for (int k = NLEV - 1; k >= 0; --k) {
                int idx = k * NGRID + i;
                acc += (bd[idx] + bf_adv[idx]) * DS[k];
                bf_integral[idx] = acc;
            }
        }

        std::memcpy(gg, check_arr(gg_arr, {NLEV}, "gg"), sizeof(gg));
        std::memcpy(tmtx, check_arr(tmtx_arr, {NLEV, NLEV}, "tmtx"), sizeof(tmtx));
        std::memcpy(whmtx, check_arr(whmtx_arr, {NLEV, NLEV}, "whmtx"), sizeof(whmtx));
        std::memcpy(gcmtx, check_arr(gcmtx_arr, {NLEV, NLEV}, "gcmtx"), sizeof(gcmtx));

        copy_vec(rate_z, check_arr(rz_arr, {MMAX, NLEV}, "rate_z"), MMAX * NLEV);
        copy_vec(rate_d, check_arr(rd_arr, {MMAX, NLEV}, "rate_d"), MMAX * NLEV);
        copy_vec(rate_t, check_arr(rt_arr, {MMAX, NLEV}, "rate_t"), MMAX * NLEV);
        copy_vec(rate_q, check_arr(rq_arr, {MMAX, NLEV}, "rate_q"), MMAX * NLEV);
        const double* dptr = check_arr(diff_arr, {4, NLEV, NLEV}, "diffusion");
        for (int i = 0; i < 4; ++i) {
            diffusion[i].assign(dptr + i * NLEV * NLEV, dptr + (i + 1) * NLEV * NLEV);
        }

        for (int n = 0; n < MMAX; ++n) {
            lap[n] = -static_cast<double>(n * (n + 1)) / (ER * ER);
        }

        std::memcpy(weights, check_arr(weights_arr, {NLAT}, "weights"), sizeof(weights));
        if (basis_list.size() != MMAX || dx_imag_list.size() != MMAX || dy_real_list.size() != MMAX) {
            throw std::invalid_argument("spectral operator lists must have length 43");
        }
        int off = 0;
        for (int m = 0; m < MMAX; ++m) {
            m_offset[m] = off;
            size_t nl = static_cast<size_t>(MMAX - m);
            const double* b = check_arr(basis_list[m], {NLAT, nl}, "basis");
            const double* x = check_arr(dx_imag_list[m], {NLAT, nl}, "dx_imag");
            const double* y = check_arr(dy_real_list[m], {NLAT, nl}, "dy_real");
            basis_real[m].assign(b, b + NLAT * nl);
            dx_imag[m].assign(x, x + NLAT * nl);
            dy_real[m].assign(y, y + NLAT * nl);
            basis_real_T[m].resize(nl * NLAT);
            dx_imag_T[m].resize(nl * NLAT);
            dy_real_T[m].resize(nl * NLAT);
            w_basis[m].resize(NLAT * nl);
            w_dx_imag[m].resize(NLAT * nl);
            w_dy_real[m].resize(NLAT * nl);
            for (int lat = 0; lat < NLAT; ++lat) {
                double w = weights[lat];
                for (size_t j = 0; j < nl; ++j) {
                    double bv = b[lat * nl + j];
                    double xv = x[lat * nl + j];
                    double yv = y[lat * nl + j];
                    basis_real_T[m][j * NLAT + lat] = bv;
                    dx_imag_T[m][j * NLAT + lat] = xv;
                    dy_real_T[m][j * NLAT + lat] = yv;
                    w_basis[m][lat * nl + j] = w * bv;
                    w_dx_imag[m][lat * nl + j] = w * xv;
                    w_dy_real[m][lat * nl + j] = w * yv;
                }
            }
            eigen_m[m].resize(nl);
            inv_eigen_m[m].resize(nl);
            for (size_t j = 0; j < nl; ++j) {
                int n = m + static_cast<int>(j);
                double e = lap[n];
                eigen_m[m][j] = e;
                inv_eigen_m[m][j] = (e != 0.0) ? (1.0 / e) : 0.0;
            }
            off += static_cast<int>(nl);
        }
        m_offset[MMAX] = off;

        rfft_in.resize(100 * NGRID);
        rfft_out.resize(100 * NLAT * NFREQ);
        for (auto& sb : spec_buf) sb.resize(NLEV * NMODE);
        spec_1l.resize(NMODE);
        nmd_a.resize(NLEV * NMODE);
        nmd_b.resize(NLEV * NMODE);

        g_z.resize(NGRID3D);
        g_d.resize(NGRID3D);
        g_du.resize(NGRID3D);
        g_dv.resize(NGRID3D);
        g_ke.resize(NGRID3D);
        g_heat.resize(NGRID3D);
        g_moist.resize(NGRID3D);
        g_tv.resize(NGRID3D);
        g_tfx.resize(NGRID3D);
        g_tfy.resize(NGRID3D);
        g_qfx.resize(NGRID3D);
        g_qfy.resize(NGRID3D);
        g_ttmp.resize(NGRID3D);
        g_qtmp.resize(NGRID3D);
        g_u_new.resize(NGRID3D);
        g_v_new.resize(NGRID3D);
        g_t_new.resize(NGRID3D);
        g_q_new.resize(NGRID3D);
        g_omega.resize(NGRID3D);
        g_p_new.resize(NGRID);
        g_px.resize(NGRID);
        g_py.resize(NGRID);
        g_adv.resize(NGRID3D);
        g_pi.resize(NGRID);
        g_integ.resize(NGRID3D);
        g_sd.resize((NLEV + 1) * NGRID);
        g_omega_fac.resize(NGRID3D);
        g_tmp3d.resize(NGRID3D);
        g_tmp3d_2.resize(NGRID3D);
        g_sd_tmp.resize((NLEV - 1) * NGRID);
        g_tmp2d.resize(NGRID);

        cur_u.resize(NGRID3D); cur_v.resize(NGRID3D); cur_t.resize(NGRID3D);
        cur_p.resize(NGRID); cur_q.resize(NGRID3D);
        prev_u.resize(NGRID3D); prev_v.resize(NGRID3D); prev_t.resize(NGRID3D);
        prev_p.resize(NGRID); prev_q.resize(NGRID3D);
        sum_u.resize(NGRID3D); sum_v.resize(NGRID3D); sum_t.resize(NGRID3D);
        sum_p.resize(NGRID); sum_q.resize(NGRID3D); sum_w.resize(NGRID3D);
        sum_bu.resize(NGRID3D); sum_bv.resize(NGRID3D);
    }

    void set_forcing(
        nb::object fv_obj, nb::object fd_obj, nb::object ft_obj,
        nb::object fp_obj, nb::object fq_obj
    ) {
        has_fv = has_fd = has_ft = has_fp = has_fq = false;
        fv.clear(); fd.clear(); ft.clear(); fp.clear(); fq.clear();
        fv_spec.re.clear(); fv_spec.im.clear();
        fd_spec.re.clear(); fd_spec.im.clear();

        auto check_nonzero = [](const double* p, size_t n) {
            for (size_t i = 0; i < n; ++i) {
                if (p[i] != 0.0) return true;
            }
            return false;
        };

        if (!fv_obj.is_none()) {
            auto arr = nb::cast<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>(fv_obj);
            const double* p = check_arr(arr, {NLEV, NLAT, NLON}, "fv");
            if (check_nonzero(p, NGRID3D)) {
                has_fv = true;
                fv.assign(p, p + NGRID3D);
                fv_spec.resize(NLEV * NMODE);
                analysis_3d(fv.data(), NLEV, fv_spec);
            }
        }
        if (!fd_obj.is_none()) {
            auto arr = nb::cast<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>(fd_obj);
            const double* p = check_arr(arr, {NLEV, NLAT, NLON}, "fd");
            if (check_nonzero(p, NGRID3D)) {
                has_fd = true;
                fd.assign(p, p + NGRID3D);
                fd_spec.resize(NLEV * NMODE);
                analysis_3d(fd.data(), NLEV, fd_spec);
            }
        }
        if (!ft_obj.is_none()) {
            auto arr = nb::cast<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>(ft_obj);
            const double* p = check_arr(arr, {NLEV, NLAT, NLON}, "ft");
            if (check_nonzero(p, NGRID3D)) {
                has_ft = true;
                ft.assign(p, p + NGRID3D);
            }
        }
        if (!fp_obj.is_none()) {
            auto arr = nb::cast<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>(fp_obj);
            const double* p = check_arr(arr, {NLAT, NLON}, "fp");
            if (check_nonzero(p, NGRID)) {
                has_fp = true;
                fp.assign(p, p + NGRID);
            }
        }
        if (!fq_obj.is_none()) {
            auto arr = nb::cast<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>(fq_obj);
            const double* p = check_arr(arr, {NLEV, NLAT, NLON}, "fq");
            if (check_nonzero(p, NGRID3D)) {
                has_fq = true;
                fq.assign(p, p + NGRID3D);
            }
        }
    }

    void register_dt_matrices(
        double dt,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> solve_arr,
        std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>> diff_list,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> one_d_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> one_t_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> two_z_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> two_t_arr,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> two_q_arr
    ) {
        DtCacheEntry entry;
        const double* s_ptr = check_arr(solve_arr, {MMAX, NLEV, NLEV}, "solve");
        entry.solve.assign(s_ptr, s_ptr + MMAX * NLEV * NLEV);
        if (diff_list.size() != 4) throw std::invalid_argument("diff_list must have 4 matrices");
        for (int i = 0; i < 4; ++i) {
            const double* d_ptr = check_arr(diff_list[i], {NLEV, NLEV}, "diff");
            entry.diff[i].assign(d_ptr, d_ptr + NLEV * NLEV);
        }
        auto cp_fac = [](std::vector<double>& dst, const auto& arr, const char* name) {
            const double* p = check_arr(arr, {NLEV, MMAX}, name);
            dst.assign(p, p + NLEV * MMAX);
        };
        cp_fac(entry.one_d, one_d_arr, "one_d");
        cp_fac(entry.one_t, one_t_arr, "one_t");
        cp_fac(entry.two_z, two_z_arr, "two_z");
        cp_fac(entry.two_t, two_t_arr, "two_t");
        cp_fac(entry.two_q, two_q_arr, "two_q");
        dt_cache[dt] = std::move(entry);
    }

    bool has_dt(double dt) const {
        return dt_cache.find(dt) != dt_cache.end();
    }

    void rfft_batch(const double* in, cdouble* out, int n_slices) {
        pocketfft::shape_t shape{static_cast<size_t>(n_slices * NLAT), static_cast<size_t>(NLON)};
        pocketfft::stride_t stride_in{static_cast<ptrdiff_t>(NLON * sizeof(double)),
                                      static_cast<ptrdiff_t>(sizeof(double))};
        pocketfft::stride_t stride_out{static_cast<ptrdiff_t>(NFREQ * sizeof(cdouble)),
                                       static_cast<ptrdiff_t>(sizeof(cdouble))};
        size_t nt = (nthreads_ > 1 && n_slices >= 4) ? static_cast<size_t>(nthreads_) : 1;
        pocketfft::r2c(shape, stride_in, stride_out, 1, pocketfft::FORWARD,
                       in, out, 1.0 / static_cast<double>(NLON), nt);
    }

    void irfft_batch(const cdouble* in, double* out, int n_slices) {
        pocketfft::shape_t shape{static_cast<size_t>(n_slices * NLAT), static_cast<size_t>(NLON)};
        pocketfft::stride_t stride_in{static_cast<ptrdiff_t>(NFREQ * sizeof(cdouble)),
                                      static_cast<ptrdiff_t>(sizeof(cdouble))};
        pocketfft::stride_t stride_out{static_cast<ptrdiff_t>(NLON * sizeof(double)),
                                       static_cast<ptrdiff_t>(sizeof(double))};
        size_t nt = (nthreads_ > 1 && n_slices >= 4) ? static_cast<size_t>(nthreads_) : 1;
        pocketfft::c2r(shape, stride_in, stride_out, 1, pocketfft::BACKWARD,
                       in, out, 1.0, nt);
    }

    void analysis_from_rfft(const cdouble* __restrict__ f, int n_slices, SpecSoA& spec_out) {
        double* __restrict__ out_r = spec_out.re.data();
        double* __restrict__ out_i = spec_out.im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const double* __restrict__ P = w_basis[m].data();
            const size_t off = static_cast<size_t>(m_offset[m]) * n_slices;
            double* __restrict__ om_r = out_r + off;
            double* __restrict__ om_i = out_i + off;
            for (int k = 0; k < n_slices; ++k) {
                double acc_r[MMAX] = {0};
                double acc_i[MMAX] = {0};
                const cdouble* __restrict__ fk = f + static_cast<size_t>(k) * NLAT * NFREQ + m;
                for (int lat = 0; lat < NLAT; ++lat) {
                    const cdouble a = fk[lat * NFREQ];
                    const double ar = a.real(), ai = a.imag();
                    const double* __restrict__ Plat = P + lat * nl;
                    for (int j = 0; j < nl; ++j) {
                        const double p = Plat[j];
                        acc_r[j] += ar * p;
                        acc_i[j] += ai * p;
                    }
                }
                double* __restrict__ row_r = om_r + k * nl;
                double* __restrict__ row_i = om_i + k * nl;
                for (int j = 0; j < nl; ++j) {
                    row_r[j] = acc_r[j];
                    row_i[j] = acc_i[j];
                }
            }
        };
        if (nthreads_ == 1 || n_slices <= 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
    }

    void analysis_3d(const double* grid, int n_slices, SpecSoA& spec_out) {
        rfft_batch(grid, rfft_out.data(), n_slices);
        analysis_from_rfft(rfft_out.data(), n_slices, spec_out);
    }

    void zero_rfft_tail(cdouble* __restrict__ f, int n_slices) {
        const size_t rows = static_cast<size_t>(n_slices) * NLAT;
        for (size_t r = 0; r < rows; ++r) {
            std::memset(f + r * NFREQ + MMAX, 0, static_cast<size_t>(NFREQ - MMAX) * sizeof(cdouble));
        }
    }

    void synthesis_3d(const SpecSoA& spec_in, int n_slices, double* grid_out) {
        cdouble* __restrict__ f = rfft_out.data();
        zero_rfft_tail(f, n_slices);
        const double* __restrict__ in_r = spec_in.re.data();
        const double* __restrict__ in_i = spec_in.im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const double* __restrict__ PT = basis_real_T[m].data();
            const size_t off = static_cast<size_t>(m_offset[m]) * n_slices;
            const double* __restrict__ im_r = in_r + off;
            const double* __restrict__ im_i = in_i + off;
            for (int k = 0; k < n_slices; ++k) {
                const double* __restrict__ row_r = im_r + k * nl;
                const double* __restrict__ row_i = im_i + k * nl;
                cdouble* __restrict__ fk = f + static_cast<size_t>(k) * NLAT * NFREQ + m;
                double acc_r[NLAT] = {0};
                double acc_i[NLAT] = {0};
                for (int j = 0; j < nl; ++j) {
                    const double vr = row_r[j];
                    const double vi = row_i[j];
                    const double* __restrict__ Pj = PT + j * NLAT;
                    for (int lat = 0; lat < NLAT; ++lat) {
                        const double p = Pj[lat];
                        acc_r[lat] += vr * p;
                        acc_i[lat] += vi * p;
                    }
                }
                for (int lat = 0; lat < NLAT; ++lat) {
                    fk[lat * NFREQ] = cdouble(acc_r[lat], acc_i[lat]);
                }
            }
        };
        if (nthreads_ == 1 || n_slices <= 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
        irfft_batch(rfft_out.data(), grid_out, n_slices);
    }

    void gradient_3d(const SpecSoA& spec_in, int n_slices, double* gx_out, double* gy_out) {
        size_t half_sz = static_cast<size_t>(n_slices) * NLAT * NFREQ;
        cdouble* __restrict__ fx = rfft_out.data();
        cdouble* __restrict__ fy = rfft_out.data() + half_sz;
        zero_rfft_tail(fx, 2 * n_slices);
        const double* __restrict__ in_r = spec_in.re.data();
        const double* __restrict__ in_i = spec_in.im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const double* __restrict__ XT = dx_imag_T[m].data();
            const double* __restrict__ YT = dy_real_T[m].data();
            const size_t off = static_cast<size_t>(m_offset[m]) * n_slices;
            const double* __restrict__ im_r = in_r + off;
            const double* __restrict__ im_i = in_i + off;
            for (int k = 0; k < n_slices; ++k) {
                const double* __restrict__ row_r = im_r + k * nl;
                const double* __restrict__ row_i = im_i + k * nl;
                cdouble* __restrict__ fxk = fx + static_cast<size_t>(k) * NLAT * NFREQ + m;
                cdouble* __restrict__ fyk = fy + static_cast<size_t>(k) * NLAT * NFREQ + m;
                double sx_r[NLAT] = {0}, sx_i[NLAT] = {0};
                double sy_r[NLAT] = {0}, sy_i[NLAT] = {0};
                for (int j = 0; j < nl; ++j) {
                    const double vr = row_r[j];
                    const double vi = row_i[j];
                    const double* __restrict__ Xj = XT + j * NLAT;
                    const double* __restrict__ Yj = YT + j * NLAT;
                    for (int lat = 0; lat < NLAT; ++lat) {
                        const double xr = Xj[lat];
                        const double yr = Yj[lat];
                        sx_r[lat] -= vi * xr;
                        sx_i[lat] += vr * xr;
                        sy_r[lat] += vr * yr;
                        sy_i[lat] += vi * yr;
                    }
                }
                for (int lat = 0; lat < NLAT; ++lat) {
                    fxk[lat * NFREQ] = cdouble(sx_r[lat], sx_i[lat]);
                    fyk[lat * NFREQ] = cdouble(sy_r[lat], sy_i[lat]);
                }
            }
        };
        if (nthreads_ == 1 || n_slices <= 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
        irfft_batch(fx, gx_out, n_slices);
        irfft_batch(fy, gy_out, n_slices);
    }

    void analyze_wind_from_rfft(const cdouble* __restrict__ fu, const cdouble* __restrict__ fv_f,
                                int n_slices, SpecSoA& zeta_out, SpecSoA& div_out) {
        double* __restrict__ zr = zeta_out.re.data();
        double* __restrict__ zi = zeta_out.im.data();
        double* __restrict__ dr = div_out.re.data();
        double* __restrict__ di = div_out.im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const double* __restrict__ X = w_dx_imag[m].data();
            const double* __restrict__ Y = w_dy_real[m].data();
            const size_t off = static_cast<size_t>(m_offset[m]) * n_slices;
            double* __restrict__ zmr = zr + off;
            double* __restrict__ zmi = zi + off;
            double* __restrict__ dmr = dr + off;
            double* __restrict__ dmi = di + off;
            for (int k = 0; k < n_slices; ++k) {
                double acc_zr[MMAX] = {0}, acc_zi[MMAX] = {0};
                double acc_dr[MMAX] = {0}, acc_di[MMAX] = {0};
                const cdouble* __restrict__ fuk = fu + static_cast<size_t>(k) * NLAT * NFREQ + m;
                const cdouble* __restrict__ fvk = fv_f + static_cast<size_t>(k) * NLAT * NFREQ + m;
                for (int lat = 0; lat < NLAT; ++lat) {
                    const cdouble a = fuk[lat * NFREQ];
                    const cdouble b = fvk[lat * NFREQ];
                    const double ar = a.real(), ai = a.imag();
                    const double br = b.real(), bi = b.imag();
                    const double* __restrict__ Xlat = X + lat * nl;
                    const double* __restrict__ Ylat = Y + lat * nl;
                    for (int j = 0; j < nl; ++j) {
                        const double xr = Xlat[j];
                        const double yr = Ylat[j];
                        acc_zr[j] += ar * yr - bi * xr;
                        acc_zi[j] += ai * yr + br * xr;
                        acc_dr[j] += -ai * xr - br * yr;
                        acc_di[j] +=  ar * xr - bi * yr;
                    }
                }
                double* __restrict__ zrr = zmr + k * nl;
                double* __restrict__ zri = zmi + k * nl;
                double* __restrict__ drr = dmr + k * nl;
                double* __restrict__ dri = dmi + k * nl;
                for (int j = 0; j < nl; ++j) {
                    zrr[j] = acc_zr[j];
                    zri[j] = acc_zi[j];
                    drr[j] = acc_dr[j];
                    dri[j] = acc_di[j];
                }
            }
        };
        if (nthreads_ == 1 || n_slices <= 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
    }

    void analyze_wind_3d(const double* u, const double* v, int n_slices, SpecSoA& zeta_out, SpecSoA& div_out) {
        size_t grid_sz = static_cast<size_t>(n_slices) * NGRID;
        std::memcpy(rfft_in.data(), u, grid_sz * sizeof(double));
        std::memcpy(rfft_in.data() + grid_sz, v, grid_sz * sizeof(double));
        rfft_batch(rfft_in.data(), rfft_out.data(), 2 * n_slices);
        size_t half_sz = static_cast<size_t>(n_slices) * NLAT * NFREQ;
        analyze_wind_from_rfft(rfft_out.data(), rfft_out.data() + half_sz, n_slices, zeta_out, div_out);
    }

    void wind_3d(const SpecSoA& zeta, const SpecSoA& div, int n_slices, double* u_out, double* v_out) {
        const size_t half_sz = static_cast<size_t>(n_slices) * NLAT * NFREQ;
        cdouble* __restrict__ fu = rfft_out.data();
        cdouble* __restrict__ fv_out = rfft_out.data() + half_sz;
        zero_rfft_tail(fu, 2 * n_slices);
        const double* __restrict__ zr = zeta.re.data();
        const double* __restrict__ zi = zeta.im.data();
        const double* __restrict__ dr = div.re.data();
        const double* __restrict__ di = div.im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const double* __restrict__ ie = inv_eigen_m[m].data();
            const double* __restrict__ XT = dx_imag_T[m].data();
            const double* __restrict__ YT = dy_real_T[m].data();
            const size_t off = static_cast<size_t>(m_offset[m]) * n_slices;
            const double* __restrict__ zmr = zr + off;
            const double* __restrict__ zmi = zi + off;
            const double* __restrict__ dmr = dr + off;
            const double* __restrict__ dmi = di + off;
            for (int k = 0; k < n_slices; ++k) {
                const double* __restrict__ zrr = zmr + k * nl;
                const double* __restrict__ zri = zmi + k * nl;
                const double* __restrict__ drr = dmr + k * nl;
                const double* __restrict__ dri = dmi + k * nl;
                cdouble* __restrict__ fuk = fu + static_cast<size_t>(k) * NLAT * NFREQ + m;
                cdouble* __restrict__ fvk = fv_out + static_cast<size_t>(k) * NLAT * NFREQ + m;
                double su_r[NLAT] = {0}, su_i[NLAT] = {0};
                double sv_r[NLAT] = {0}, sv_i[NLAT] = {0};
                for (int j = 0; j < nl; ++j) {
                    const double s = ie[j];
                    const double izr = zrr[j] * s;
                    const double izi = zri[j] * s;
                    const double idr = drr[j] * s;
                    const double idi = dri[j] * s;
                    const double* __restrict__ Xj = XT + j * NLAT;
                    const double* __restrict__ Yj = YT + j * NLAT;
                    for (int lat = 0; lat < NLAT; ++lat) {
                        const double xr = Xj[lat];
                        const double yr = Yj[lat];
                        su_r[lat] += -idi * xr - izr * yr;
                        su_i[lat] +=  idr * xr - izi * yr;
                        sv_r[lat] +=  idr * yr - izi * xr;
                        sv_i[lat] +=  idi * yr + izr * xr;
                    }
                }
                for (int lat = 0; lat < NLAT; ++lat) {
                    fuk[lat * NFREQ] = cdouble(su_r[lat], su_i[lat]);
                    fvk[lat * NFREQ] = cdouble(sv_r[lat], sv_i[lat]);
                }
            }
        };
        if (nthreads_ == 1 || n_slices <= 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
        irfft_batch(fu, u_out, n_slices);
        irfft_batch(fv_out, v_out, n_slices);
    }

    void compute_continuity(const double* __restrict__ div, const double* __restrict__ adv,
                            double* __restrict__ integ, double* __restrict__ sd,
                            double* __restrict__ omega_fac) {
        auto run_range = [&](int i0, int i1) {
            {
                const int k = NLEV - 1;
                const double ds_k = DS[k];
                const double sig_k = SIG[k];
                const double sigdiff_k = SIGDIFF[k];
                const double* __restrict__ div_k = div + k * NGRID;
                const double* __restrict__ adv_k = adv + k * NGRID;
                double* __restrict__ integ_k = integ + k * NGRID;
                double* __restrict__ omega_k = omega_fac + k * NGRID;
                for (int i = i0; i < i1; ++i) {
                    double a_val = adv_k[i];
                    double flux = div_k[i] + a_val;
                    integ_k[i] = flux * ds_k;
                    omega_k[i] = sig_k * a_val - sigdiff_k * flux;
                }
            }
            for (int k = NLEV - 2; k >= 0; --k) {
                const double ds_k = DS[k];
                const double sig_k = SIG[k];
                const double sigdiff_k = SIGDIFF[k];
                const double* __restrict__ div_k = div + k * NGRID;
                const double* __restrict__ adv_k = adv + k * NGRID;
                const double* __restrict__ integ_next = integ + (k + 1) * NGRID;
                double* __restrict__ integ_k = integ + k * NGRID;
                double* __restrict__ omega_k = omega_fac + k * NGRID;
                for (int i = i0; i < i1; ++i) {
                    double a_val = adv_k[i];
                    double flux = div_k[i] + a_val;
                    double next_int = integ_next[i];
                    integ_k[i] = next_int + flux * ds_k;
                    omega_k[i] = sig_k * a_val - sigdiff_k * flux - next_int;
                }
            }
            const double* __restrict__ top_int = integ;
            for (int k = 0; k < NLEV; ++k) {
                const double half_k = HALF[k];
                const double* __restrict__ integ_k = integ + k * NGRID;
                double* __restrict__ sd_k = sd + k * NGRID;
                for (int i = i0; i < i1; ++i) {
                    sd_k[i] = half_k * top_int[i] - integ_k[i];
                }
            }
            {
                const double half_nlev = HALF[NLEV];
                double* __restrict__ sd_last = sd + NLEV * NGRID;
                for (int i = i0; i < i1; ++i) {
                    sd_last[i] = half_nlev * top_int[i];
                }
            }
        };
        if (nthreads_ == 1) {
            run_range(0, NGRID);
        } else {
            pool_.parallel_for([&](int tid) {
                int i0 = (NGRID * tid) / nthreads_;
                int i1 = (NGRID * (tid + 1)) / nthreads_;
                run_range(i0, i1);
            });
        }
    }

    void centered_add(const double* field, const double* sd, double* out, bool accumulate) {
        auto run_range = [&](int i0, int i1) {
            for (int k = 0; k < NLEV - 1; ++k) {
                const double* f0 = field + k * NGRID;
                const double* f1 = field + (k + 1) * NGRID;
                const double* sdp = sd + (k + 1) * NGRID;
                double* dst = g_sd_tmp.data() + k * NGRID;
                for (int i = i0; i < i1; ++i) {
                    dst[i] = (f1[i] - f0[i]) * sdp[i] * 0.5;
                }
            }
            {
                double inv_ds = 1.0 / DS[0];
                const double* f0 = g_sd_tmp.data();
                double* dst = out;
                if (accumulate) {
                    for (int i = i0; i < i1; ++i) dst[i] += f0[i] * inv_ds;
                } else {
                    for (int i = i0; i < i1; ++i) dst[i] = f0[i] * inv_ds;
                }
            }
            for (int k = 1; k < NLEV - 1; ++k) {
                double inv_ds = 1.0 / DS[k];
                const double* fm = g_sd_tmp.data() + (k - 1) * NGRID;
                const double* fp = g_sd_tmp.data() + k * NGRID;
                double* dst = out + k * NGRID;
                if (accumulate) {
                    for (int i = i0; i < i1; ++i) dst[i] += (fm[i] + fp[i]) * inv_ds;
                } else {
                    for (int i = i0; i < i1; ++i) dst[i] = (fm[i] + fp[i]) * inv_ds;
                }
            }
            {
                double inv_ds = 1.0 / DS[NLEV - 1];
                const double* fl = g_sd_tmp.data() + (NLEV - 2) * NGRID;
                double* dst = out + (NLEV - 1) * NGRID;
                if (accumulate) {
                    for (int i = i0; i < i1; ++i) dst[i] += fl[i] * inv_ds;
                } else {
                    for (int i = i0; i < i1; ++i) dst[i] = fl[i] * inv_ds;
                }
            }
        };
        if (nthreads_ == 1) {
            run_range(0, NGRID);
        } else {
            pool_.parallel_for([&](int tid) {
                int i0 = (NGRID * tid) / nthreads_;
                int i1 = (NGRID * (tid + 1)) / nthreads_;
                run_range(i0, i1);
            });
        }
    }

    void thermal_add(const double* t, const double* tv,
                     const double* integ, const double* sd, const double* adv,
                     double* out, bool accumulate) {
        auto run_range = [&](int i0, int i1) {
            for (int k = 0; k < NLEV; ++k) {
                double a_k = ALPHA[k];
                const double* tvk = tv + k * NGRID;
                const double* intk = integ + k * NGRID;
                double* rk = g_tmp3d.data() + k * NGRID;
                for (int i = i0; i < i1; ++i) {
                    rk[i] = -(a_k * tvk[i] * intk[i]);
                }
            }
            for (int k = 0; k < NLEV - 1; ++k) {
                double atf = ATF[k + 1];
                double btf = BTF[k];
                double beta_k = BETA[k];
                const double* t0 = t + k * NGRID;
                const double* t1 = t + (k + 1) * NGRID;
                const double* tv0 = tv + k * NGRID;
                const double* flux = sd + (k + 1) * NGRID;
                const double* int1 = integ + (k + 1) * NGRID;
                double* r0 = g_tmp3d.data() + k * NGRID;
                double* r1 = g_tmp3d.data() + (k + 1) * NGRID;
                for (int i = i0; i < i1; ++i) {
                    double mid = atf * t1[i] + btf * t0[i];
                    double fl = flux[i];
                    r1[i] -= (mid - t1[i]) * fl;
                    r0[i] -= (t0[i] - mid) * fl + beta_k * tv0[i] * int1[i];
                }
            }
            for (int k = 0; k < NLEV; ++k) {
                double inv_ds = 1.0 / DS[k];
                double sk = SKAPPA[k];
                const double* rk = g_tmp3d.data() + k * NGRID;
                const double* tvk = tv + k * NGRID;
                const double* advk = adv + k * NGRID;
                double* dst = out + k * NGRID;
                if (accumulate) {
                    for (int i = i0; i < i1; ++i) {
                        dst[i] += rk[i] * inv_ds + sk * tvk[i] * advk[i];
                    }
                } else {
                    for (int i = i0; i < i1; ++i) {
                        dst[i] = rk[i] * inv_ds + sk * tvk[i] * advk[i];
                    }
                }
            }
        };
        if (nthreads_ == 1) {
            run_range(0, NGRID);
        } else {
            pool_.parallel_for([&](int tid) {
                int i0 = (NGRID * tid) / nthreads_;
                int i1 = (NGRID * (tid + 1)) / nthreads_;
                run_range(i0, i1);
            });
        }
    }

    // NMDCOR CORDIF (dynamics/ddifc.F:6-67): correct a grid field with the
    // vertical gradient of the spectral diffusion tendency implied by the
    // new-time log surface pressure.  The spectral weights use total
    // wavenumber n = m + j (wd = 0 here) and the effective DIF rate.
    void cordif_apply(double* field, const std::vector<double>& rate, double dt) {
        const double two_dt = 2.0 * dt;
        const double* lp_re = spec_1l.re.data();
        const double* lp_im = spec_1l.im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const size_t base = static_cast<size_t>(m_offset[m]) * NLEV;
            double* out_r = nmd_a.re.data() + base;
            double* out_i = nmd_a.im.data() + base;
            const double* lr = lp_re + m_offset[m];
            const double* li = lp_im + m_offset[m];
            for (int k = 0; k < NLEV; ++k) {
                const double scale = SIG[k] * two_dt;
                for (int j = 0; j < nl; ++j) {
                    const double r = rate[(m + j) * NLEV + k];
                    out_r[k * nl + j] = -(lr[j] * r) * scale;
                    out_i[k * nl + j] = -(li[j] * r) * scale;
                }
            }
        };
        if (nthreads_ == 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
        // W2G: synthesize the tendency to the grid (g_tmp3d scratch).
        synthesis_3d(nmd_a, NLEV, g_tmp3d.data());
        // Bottom-to-top in-place update: level k reads the already corrected
        // k-1 and the not-yet-corrected k+1 (ddifc.F:55-64).
        for (int k = 0; k < NLEV; ++k) {
            const int kp = std::min(k + 1, NLEV - 1);
            const int km = std::max(k - 1, 0);
            const double denom = SIG[kp] - SIG[km];
            const double* fp = field + kp * NGRID;
            const double* fm = field + km * NGRID;
            double* fk = field + k * NGRID;
            const double* gt = g_tmp3d.data() + k * NGRID;
            if (nthreads_ == 1) {
                for (int i = 0; i < NGRID; ++i) {
                    double gdds = (fp[i] - fm[i]) / denom;
                    fk[i] -= gdds * gt[i];
                }
            } else {
                pool_.parallel_for([&](int tid) {
                    int i0 = (NGRID * tid) / nthreads_;
                    int i1 = (NGRID * (tid + 1)) / nthreads_;
                    for (int i = i0; i < i1; ++i) {
                        double gdds = (fp[i] - fm[i]) / denom;
                        fk[i] -= gdds * gt[i];
                    }
                });
            }
        }
    }

    // NMDCOR CORFRC (dynamics/ddifc.F:69-129): frictional heating from the
    // new-time spectral vorticity/divergence multiplied by -DIFV/-DIFD and
    // converted back to grid winds (VDW2UV), using the new grid winds and CP.
    void corfrc_apply(double* t_field, const double* u, const double* v, double dt) {
        const double* vor_r = spec_buf[0].re.data();
        const double* vor_i = spec_buf[0].im.data();
        const double* div_r = spec_buf[1].re.data();
        const double* div_i = spec_buf[1].im.data();
        auto run_m = [&](int m) {
            const int nl = MMAX - m;
            const size_t base = static_cast<size_t>(m_offset[m]) * NLEV;
            double* wr = nmd_a.re.data() + base;
            double* wi = nmd_a.im.data() + base;
            double* vr = nmd_b.re.data() + base;
            double* vi = nmd_b.im.data() + base;
            for (int k = 0; k < NLEV; ++k) {
                for (int j = 0; j < nl; ++j) {
                    const int q = k * nl + j;
                    const int ridx = (m + j) * NLEV + k;
                    const double rv = -rate_z[ridx];
                    const double rd = -rate_d[ridx];
                    wr[q] = rv * vor_r[base + q];
                    wi[q] = rv * vor_i[base + q];
                    vr[q] = rd * div_r[base + q];
                    vi[q] = rd * div_i[base + q];
                }
            }
        };
        if (nthreads_ == 1) {
            for (int m = 0; m < MMAX; ++m) run_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_m(m);
            });
        }
        // VDW2UV to grid winds (g_tmp3d/g_tmp3d_2 scratch).
        wind_3d(nmd_a, nmd_b, NLEV, g_tmp3d.data(), g_tmp3d_2.data());
        const double two_dt = 2.0 * dt;
        auto run_heat = [&](size_t i0, size_t i1) {
            for (size_t i = i0; i < i1; ++i) {
                t_field[i] -= (u[i] * g_tmp3d[i] + v[i] * g_tmp3d_2[i]) / CP * two_dt;
            }
        };
        if (nthreads_ == 1) {
            run_heat(0, NGRID3D);
        } else {
            pool_.parallel_for([&](int tid) {
                size_t i0 = (static_cast<size_t>(NGRID3D) * tid) / nthreads_;
                size_t i1 = (static_cast<size_t>(NGRID3D) * (tid + 1)) / nthreads_;
                run_heat(i0, i1);
            });
        }
    }

    // One full model step.
    // Outputs: g_u_new, g_v_new, g_t_new, g_p_new, g_q_new, g_omega
    // If !startup, b (bu_s..bq_s) is blended in-place.
    void step_internal(
        const double* au, const double* av, const double* at, const double* ap, const double* aq,
        double* bu_s, double* bv_s, double* bt_s, double* bp_s, double* bq_s,
        double dt, bool use_forcing, bool startup
    ) {
        auto it = dt_cache.find(dt);
        if (it == dt_cache.end()) {
            throw std::runtime_error("dt matrices not registered for dt");
        }
        const DtCacheEntry& dte = it->second;

        // 1. Analyze previous state `b` -> old spectral:
        //    spec_buf[0]=old_z, spec_buf[1]=old_d, spec_buf[2]=old_t, spec_buf[3]=old_q, spec_1l=old_logp
        for (int i = 0; i < NGRID; ++i) {
            g_tmp2d[i] = std::log(bp[i] + bp_s[i]) - logp[i];
        }
        std::memcpy(rfft_in.data(), bu_s, NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + NGRID3D, bv_s, NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 2 * NGRID3D, bt_s, NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 3 * NGRID3D, bq_s, NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 4 * NGRID3D, g_tmp2d.data(), NGRID * sizeof(double));
        rfft_batch(rfft_in.data(), rfft_out.data(), 4 * NLEV + 1);
        const size_t lev_spec = static_cast<size_t>(NLEV) * NLAT * NFREQ;
        analyze_wind_from_rfft(rfft_out.data(), rfft_out.data() + lev_spec, NLEV, spec_buf[0], spec_buf[1]);
        analysis_from_rfft(rfft_out.data() + 2 * lev_spec, NLEV, spec_buf[2]);
        analysis_from_rfft(rfft_out.data() + 3 * lev_spec, NLEV, spec_buf[3]);
        analysis_from_rfft(rfft_out.data() + 4 * lev_spec, 1, spec_1l);

        // 2. Tendency on `a`
        analyze_wind_3d(au, av, NLEV, spec_buf[4], spec_buf[5]);
        synthesis_3d(spec_buf[4], NLEV, g_z.data());
        synthesis_3d(spec_buf[5], NLEV, g_d.data());

        for (int i = 0; i < NGRID; ++i) {
            g_tmp2d[i] = std::log(bp[i] + ap[i]) - logp[i];
        }
        analysis_3d(g_tmp2d.data(), 1, spec_buf[4]);
        gradient_3d(spec_buf[4], 1, g_px.data(), g_py.data());

        for (int k = 0; k < NLEV; ++k) {
            const double* auk = au + k * NGRID;
            const double* avk = av + k * NGRID;
            const double* buk = bu.data() + k * NGRID;
            const double* bvk = bv.data() + k * NGRID;
            double* advk = g_adv.data() + k * NGRID;
            for (int i = 0; i < NGRID; ++i) {
                advk[i] = auk[i] * bx[i] + buk[i] * g_px[i] + avk[i] * by[i] + bvk[i] * g_py[i];
            }
        }

        compute_continuity(g_d.data(), g_adv.data(), g_integ.data(), g_sd.data(), g_omega_fac.data());

        for (int i = 0; i < NGRID; ++i) {
            double ds_d = 0.0;
            for (int k = 0; k < NLEV; ++k) {
                ds_d += DS[k] * g_d[k * NGRID + i];
            }
            double val = -g_integ[i] + ds_d;
            if (use_forcing && has_fp) val += fp[i];
            g_pi[i] = val;
        }

        auto run_tv_du_dv_k = [&](int k0, int k1) {
            for (int k = k0; k < k1; ++k) {
                double kk = k_skappa[k];
                const double* auk = au + k * NGRID;
                const double* avk = av + k * NGRID;
                const double* atk = at + k * NGRID;
                const double* aqk = aq + k * NGRID;
                const double* btk = bt.data() + k * NGRID;
                const double* bqk = bq.data() + k * NGRID;
                const double* buk = bu.data() + k * NGRID;
                const double* bvk = bv.data() + k * NGRID;
                const double* zk = g_z.data() + k * NGRID;
                double* tvk = g_tv.data() + k * NGRID;
                const double* tvbk = tvbar.data() + k * NGRID;
                const double* absk = absolute.data() + k * NGRID;
                double* duk = g_du.data() + k * NGRID;
                double* dvk = g_dv.data() + k * NGRID;
                for (int i = 0; i < NGRID; ++i) {
                    double tv_val = atk[i] + EPSVT * (atk[i] * bqk[i] + btk[i] * aqk[i]);
                    tvk[i] = tv_val;
                    duk[i] = avk[i] * absk[i] + bvk[i] * zk[i]
                             - (tv_val * bx[i] + tvbk[i] * g_px[i]) * kk;
                    dvk[i] = -auk[i] * absk[i] - buk[i] * zk[i]
                             - (tv_val * by[i] + tvbk[i] * g_py[i]) * kk;
                }
            }
        };
        if (nthreads_ == 1) {
            run_tv_du_dv_k(0, NLEV);
        } else {
            pool_.parallel_for([&](int tid) {
                int k0 = (NLEV * tid) / nthreads_;
                int k1 = (NLEV * (tid + 1)) / nthreads_;
                if (k0 < k1) run_tv_du_dv_k(k0, k1);
            });
        }
        centered_add(bu.data(), g_sd.data(), g_du.data(), true);
        centered_add(au, bf_sigma_dot.data(), g_du.data(), true);
        centered_add(bv.data(), g_sd.data(), g_dv.data(), true);
        centered_add(av, bf_sigma_dot.data(), g_dv.data(), true);

        // 2g. ke = geopotential_diff + a.u*b.u + a.v*b.v -> k-outer, l-mid, i-inner for AVX2!
        auto run_ke_k = [&](int k0, int k1) {
            for (int k = k0; k < k1; ++k) {
                double* kek = g_ke.data() + k * NGRID;
                const double* wrow = WW + k * NLEV;
                const double* auk = au + k * NGRID;
                const double* avk = av + k * NGRID;
                const double* buk = bu.data() + k * NGRID;
                const double* bvk = bv.data() + k * NGRID;
                for (int i = 0; i < NGRID; ++i) {
                    kek[i] = auk[i] * buk[i] + avk[i] * bvk[i];
                }
                for (int l = 0; l <= k; ++l) {
                    double wkl = wrow[l];
                    if (wkl == 0.0) continue;
                    const double* tvl = g_tv.data() + l * NGRID;
                    const double* atl = at + l * NGRID;
                    for (int i = 0; i < NGRID; ++i) {
                        kek[i] += wkl * (tvl[i] - atl[i]);
                    }
                }
            }
        };
        if (nthreads_ == 1) {
            run_ke_k(0, NLEV);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int k = tid; k < NLEV; k += nthreads_) {
                    run_ke_k(k, k + 1);
                }
            });
        }

        // wz -> spec_buf[4], wd -> spec_buf[5], spec(ke) -> spec_buf[6]
        std::memcpy(rfft_in.data(), g_du.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + NGRID3D, g_dv.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 2 * NGRID3D, g_ke.data(), NGRID3D * sizeof(double));
        rfft_batch(rfft_in.data(), rfft_out.data(), 3 * NLEV);
        analyze_wind_from_rfft(rfft_out.data(), rfft_out.data() + lev_spec, NLEV, spec_buf[4], spec_buf[5]);
        analysis_from_rfft(rfft_out.data() + 2 * lev_spec, NLEV, spec_buf[6]);
        for (int m = 0; m < MMAX; ++m) {
            int nl = MMAX - m;
            const double* em = eigen_m[m].data();
            double* __restrict__ wdm_r = spec_buf[5].re.data() + m_offset[m] * NLEV;
            double* __restrict__ wdm_i = spec_buf[5].im.data() + m_offset[m] * NLEV;
            const double* __restrict__ kem_r = spec_buf[6].re.data() + m_offset[m] * NLEV;
            const double* __restrict__ kem_i = spec_buf[6].im.data() + m_offset[m] * NLEV;
            for (int k = 0; k < NLEV; ++k) {
                for (int j = 0; j < nl; ++j) {
                    wdm_r[k * nl + j] -= kem_r[k * nl + j] * em[j];
                    wdm_i[k * nl + j] -= kem_i[k * nl + j] * em[j];
                }
            }
        }
        if (use_forcing && has_fv) {
            for (size_t i = 0; i < NLEV * NMODE; ++i) {
                spec_buf[4].re[i] += fv_spec.re[i];
                spec_buf[4].im[i] += fv_spec.im[i];
            }
        }
        if (use_forcing && has_fd) {
            for (size_t i = 0; i < NLEV * NMODE; ++i) {
                spec_buf[5].re[i] += fd_spec.re[i];
                spec_buf[5].im[i] += fd_spec.im[i];
            }
        }

        // 2j. heat = thermal(a.t, tv, bf) + thermal(b.t, tv_basic, flow) + tmtx @ d + (ft if forcing)
        thermal_add(at, g_tv.data(), bf_integral.data(), bf_sigma_dot.data(), bf_adv.data(),
                    g_heat.data(), false);
        thermal_add(bt.data(), tv_basic.data(), g_integ.data(), g_sd.data(), g_adv.data(),
                    g_heat.data(), true);
        // tmtx is 20x20, d is 20x8192 -> compute tmtx @ d in k-outer, l-mid, i-inner for AVX2!
        auto run_tmtx_k = [&](int k0, int k1) {
            for (int k = k0; k < k1; ++k) {
                double* hk = g_heat.data() + k * NGRID;
                const double* trow = tmtx + k * NLEV;
                for (int l = 0; l < NLEV; ++l) {
                    double tkl = trow[l];
                    if (tkl == 0.0) continue;
                    const double* dl = g_d.data() + l * NGRID;
                    for (int i = 0; i < NGRID; ++i) {
                        hk[i] += tkl * dl[i];
                    }
                }
                if (use_forcing && has_ft) {
                    const double* ftk = ft.data() + k * NGRID;
                    for (int i = 0; i < NGRID; ++i) {
                        hk[i] += ftk[i];
                    }
                }
            }
        };
        if (nthreads_ == 1) {
            run_tmtx_k(0, NLEV);
        } else {
            pool_.parallel_for([&](int tid) {
                int k0 = (NLEV * tid) / nthreads_;
                int k1 = (NLEV * (tid + 1)) / nthreads_;
                if (k0 < k1) run_tmtx_k(k0, k1);
            });
        }

        // 2k. moist = centered(b.q, flow.sd) + centered(a.q, bf.sd) + (fq if forcing)
        centered_add(bq.data(), g_sd.data(), g_moist.data(), false);
        centered_add(aq, bf_sigma_dot.data(), g_moist.data(), true);
        if (use_forcing && has_fq) {
            for (size_t i = 0; i < NGRID3D; ++i) g_moist[i] += fq[i];
        }

        // 2l. transport_terms for t and q
        auto run_transport = [&](size_t i0, size_t i1) {
            for (size_t i = i0; i < i1; ++i) {
                double au_v = au[i], av_v = av[i], bu_v = bu[i], bv_v = bv[i];
                double at_v = at[i], aq_v = aq[i];
                double btb_v = btbar[i], bq_v = bq[i];
                double bd_v = bd[i], d_v = g_d[i];
                g_tfx[i] = au_v * btb_v + bu_v * at_v;
                g_tfy[i] = av_v * btb_v + bv_v * at_v;
                g_ttmp[i] = at_v * bd_v + g_heat[i] + btb_v * d_v;
                g_qfx[i] = au_v * bq_v + bu_v * aq_v;
                g_qfy[i] = av_v * bq_v + bv_v * aq_v;
                g_qtmp[i] = aq_v * bd_v + g_moist[i] + bq_v * d_v;
            }
        };
        if (nthreads_ == 1) {
            run_transport(0, NGRID3D);
        } else {
            pool_.parallel_for([&](int tid) {
                size_t i0 = (static_cast<size_t>(NGRID3D) * tid) / nthreads_;
                size_t i1 = (static_cast<size_t>(NGRID3D) * (tid + 1)) / nthreads_;
                run_transport(i0, i1);
            });
        }
        // spec_buf[6] = t_raw, spec_buf[7] = q_raw
        std::memcpy(rfft_in.data(), g_ttmp.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + NGRID3D, g_qtmp.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 2 * NGRID3D, g_pi.data(), NGRID * sizeof(double));
        rfft_batch(rfft_in.data(), rfft_out.data(), 2 * NLEV + 1);
        analysis_from_rfft(rfft_out.data(), NLEV, spec_buf[6]);
        analysis_from_rfft(rfft_out.data() + lev_spec, NLEV, spec_buf[7]);
        analysis_from_rfft(rfft_out.data() + 2 * lev_spec, 1, spec_buf[8]);

        std::memcpy(rfft_in.data(), g_tfx.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + NGRID3D, g_qfx.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 2 * NGRID3D, g_tfy.data(), NGRID3D * sizeof(double));
        std::memcpy(rfft_in.data() + 3 * NGRID3D, g_qfy.data(), NGRID3D * sizeof(double));
        rfft_batch(rfft_in.data(), rfft_out.data(), 4 * NLEV);
        {
            size_t half_sz = static_cast<size_t>(2 * NLEV) * NLAT * NFREQ;
            const cdouble* fu = rfft_out.data();
            const cdouble* fv_f = rfft_out.data() + half_sz;
            auto run_m = [&](int m) {
                const int nl = MMAX - m;
                const double* __restrict__ X = w_dx_imag[m].data();
                const double* __restrict__ Y = w_dy_real[m].data();
                const size_t off = static_cast<size_t>(m_offset[m]) * NLEV;
                double* __restrict__ t_raw_mr = spec_buf[6].re.data() + off;
                double* __restrict__ t_raw_mi = spec_buf[6].im.data() + off;
                double* __restrict__ q_raw_mr = spec_buf[7].re.data() + off;
                double* __restrict__ q_raw_mi = spec_buf[7].im.data() + off;
                for (int k = 0; k < NLEV; ++k) {
                    double acc_tr[MMAX] = {0}, acc_ti[MMAX] = {0};
                    double acc_qr[MMAX] = {0}, acc_qi[MMAX] = {0};
                    const cdouble* __restrict__ fuk_t = fu + static_cast<size_t>(k) * NLAT * NFREQ + m;
                    const cdouble* __restrict__ fvk_t = fv_f + static_cast<size_t>(k) * NLAT * NFREQ + m;
                    const cdouble* __restrict__ fuk_q = fu + static_cast<size_t>(NLEV + k) * NLAT * NFREQ + m;
                    const cdouble* __restrict__ fvk_q = fv_f + static_cast<size_t>(NLEV + k) * NLAT * NFREQ + m;
                    for (int lat = 0; lat < NLAT; ++lat) {
                        const cdouble at_f = fuk_t[lat * NFREQ];
                        const cdouble bt_f = fvk_t[lat * NFREQ];
                        const cdouble aq_f = fuk_q[lat * NFREQ];
                        const cdouble bq_f = fvk_q[lat * NFREQ];
                        const double atr = at_f.real(), ati = at_f.imag();
                        const double btr = bt_f.real(), bti = bt_f.imag();
                        const double aqr = aq_f.real(), aqi = aq_f.imag();
                        const double bqr = bq_f.real(), bqi = bq_f.imag();
                        const double* __restrict__ Xlat = X + lat * nl;
                        const double* __restrict__ Ylat = Y + lat * nl;
                        for (int j = 0; j < nl; ++j) {
                            const double xr = Xlat[j];
                            const double yr = Ylat[j];
                            acc_tr[j] += (-ati * xr - btr * yr);
                            acc_ti[j] += ( atr * xr - bti * yr);
                            acc_qr[j] += (-aqi * xr - bqr * yr);
                            acc_qi[j] += ( aqr * xr - bqi * yr);
                        }
                    }
                    double* __restrict__ trow_r = t_raw_mr + k * nl;
                    double* __restrict__ trow_i = t_raw_mi + k * nl;
                    double* __restrict__ qrow_r = q_raw_mr + k * nl;
                    double* __restrict__ qrow_i = q_raw_mi + k * nl;
                    for (int j = 0; j < nl; ++j) {
                        trow_r[j] -= acc_tr[j];
                        trow_i[j] -= acc_ti[j];
                        qrow_r[j] -= acc_qr[j];
                        qrow_i[j] -= acc_qi[j];
                    }
                }
            };
            if (nthreads_ == 1) {
                for (int m = 0; m < MMAX; ++m) run_m(m);
            } else {
                pool_.parallel_for([&](int tid) {
                    for (int m : m_buckets_[tid]) run_m(m);
                });
            }
        }

        // Compute omega = flow.omega_factor * b.p + bf.omega_factor * a.p
        for (int k = 0; k < NLEV; ++k) {
            const double* fof = g_omega_fac.data() + k * NGRID;
            const double* bof = bf_omega_factor.data() + k * NGRID;
            double* omk = g_omega.data() + k * NGRID;
            for (int i = 0; i < NGRID; ++i) {
                omk[i] = fof[i] * bp[i] + bof[i] * ap[i];
            }
        }

        // 3. advance_spectral:
        //    old: spec_buf[0]=z, [1]=d, [2]=t, [3]=q, spec_1l=p
        //    rhs: spec_buf[4]=rz, [5]=rd, [6]=rt, [7]=rq, spec_buf[8](1L)=rp
        //    out -> overwrite spec_buf[0]=next_z, [1]=next_d, [2]=next_t, [3]=next_q, spec_1l=next_p
        double two_dt = 2.0 * dt;
        auto run_adv_m = [&](int m) {
            double adv_tmp_r[NLEV * MMAX], adv_tmp_i[NLEV * MMAX];
            double adv_phi_r[NLEV * MMAX], adv_phi_i[NLEV * MMAX];
            double adv_right_r[NLEV * MMAX], adv_right_i[NLEV * MMAX];
            double adv_mean_r[NLEV * MMAX], adv_mean_i[NLEV * MMAX];
            double adv_next_zr[NLEV * MMAX], adv_next_zi[NLEV * MMAX];
            double adv_next_dr[NLEV * MMAX], adv_next_di[NLEV * MMAX];
            double adv_next_tr[NLEV * MMAX], adv_next_ti[NLEV * MMAX];
            double adv_next_qr[NLEV * MMAX], adv_next_qi[NLEV * MMAX];
            int nl = MMAX - m;
            int off_m = m_offset[m];
            const double* ozr = spec_buf[0].re.data() + off_m * NLEV;
            const double* ozi = spec_buf[0].im.data() + off_m * NLEV;
            const double* odr = spec_buf[1].re.data() + off_m * NLEV;
            const double* odi = spec_buf[1].im.data() + off_m * NLEV;
            const double* otr = spec_buf[2].re.data() + off_m * NLEV;
            const double* oti = spec_buf[2].im.data() + off_m * NLEV;
            const double* oqr = spec_buf[3].re.data() + off_m * NLEV;
            const double* oqi = spec_buf[3].im.data() + off_m * NLEV;
            const double* opr = spec_1l.re.data() + off_m;
            const double* opi = spec_1l.im.data() + off_m;

            const double* rzr = spec_buf[4].re.data() + off_m * NLEV;
            const double* rzi = spec_buf[4].im.data() + off_m * NLEV;
            const double* rdr = spec_buf[5].re.data() + off_m * NLEV;
            const double* rdi = spec_buf[5].im.data() + off_m * NLEV;
            const double* rtr = spec_buf[6].re.data() + off_m * NLEV;
            const double* rti = spec_buf[6].im.data() + off_m * NLEV;
            const double* rqr = spec_buf[7].re.data() + off_m * NLEV;
            const double* rqi = spec_buf[7].im.data() + off_m * NLEV;
            const double* rpr = spec_buf[8].re.data() + off_m;
            const double* rpi = spec_buf[8].im.data() + off_m;

            // tmp = ot * one_t + dt * rt
            for (int k = 0; k < NLEV; ++k) {
                const double* ot_fac = dte.one_t.data() + k * MMAX + m;
                for (int j = 0; j < nl; ++j) {
                    adv_tmp_r[k * nl + j] = otr[k * nl + j] * ot_fac[j] + dt * rtr[k * nl + j];
                    adv_tmp_i[k * nl + j] = oti[k * nl + j] * ot_fac[j] + dt * rti[k * nl + j];
                }
            }
            // phi = WW @ tmp + two_t * gg * (op + dt * rp)
            for (int k = 0; k < NLEV; ++k) {
                const double* wrow = WW + k * NLEV;
                const double* mt_row = dte.two_t.data() + k * MMAX + m;
                double ggk = gg[k];
                for (int j = 0; j < nl; ++j) {
                    double sr = 0.0, si = 0.0;
                    for (int l = 0; l <= k; ++l) {
                        sr += wrow[l] * adv_tmp_r[l * nl + j];
                        si += wrow[l] * adv_tmp_i[l * nl + j];
                    }
                    double fac = mt_row[j] * ggk;
                    adv_phi_r[k * nl + j] = sr + fac * (opr[j] + dt * rpr[j]);
                    adv_phi_i[k * nl + j] = si + fac * (opi[j] + dt * rpi[j]);
                }
            }
            // right = (od * one_d + dt * rd) * two_t - dt * lap[m:] * phi
            for (int k = 0; k < NLEV; ++k) {
                const double* od_fac = dte.one_d.data() + k * MMAX + m;
                const double* mt_row = dte.two_t.data() + k * MMAX + m;
                for (int j = 0; j < nl; ++j) {
                    double vr = (odr[k * nl + j] * od_fac[j] + dt * rdr[k * nl + j]) * mt_row[j];
                    double vi = (odi[k * nl + j] * od_fac[j] + dt * rdi[k * nl + j]) * mt_row[j];
                    double dl = dt * lap[m + j];
                    adv_right_r[k * nl + j] = vr - dl * adv_phi_r[k * nl + j];
                    adv_right_i[k * nl + j] = vi - dl * adv_phi_i[k * nl + j];
                }
            }
            // mean[k, j] = sum_l solve[m+j, k, l] * right[l, j]
            for (int j = 0; j < nl; ++j) {
                const double* S = dte.solve.data() + (m + j) * NLEV * NLEV;
                for (int k = 0; k < NLEV; ++k) {
                    const double* Srow = S + k * NLEV;
                    double sr = 0.0, si = 0.0;
                    for (int l = 0; l < NLEV; ++l) {
                        sr += Srow[l] * adv_right_r[l * nl + j];
                        si += Srow[l] * adv_right_i[l * nl + j];
                    }
                    adv_mean_r[k * nl + j] = sr;
                    adv_mean_i[k * nl + j] = si;
                }
            }
            // next_z, next_d, next_t, next_q, next_p
            for (int k = 0; k < NLEV; ++k) {
                const double* tz_row = dte.two_z.data() + k * MMAX + m;
                const double* mt_row = dte.two_t.data() + k * MMAX + m;
                const double* tq_row = dte.two_q.data() + k * MMAX + m;
                const double* trow = tmtx + k * NLEV;
                for (int j = 0; j < nl; ++j) {
                    adv_next_zr[k * nl + j] = (ozr[k * nl + j] + two_dt * rzr[k * nl + j]) / tz_row[j];
                    adv_next_zi[k * nl + j] = (ozi[k * nl + j] + two_dt * rzi[k * nl + j]) / tz_row[j];
                    adv_next_dr[k * nl + j] = 2.0 * adv_mean_r[k * nl + j] - odr[k * nl + j];
                    adv_next_di[k * nl + j] = 2.0 * adv_mean_i[k * nl + j] - odi[k * nl + j];
                    double tmr = 0.0, tmi = 0.0;
                    for (int l = 0; l < NLEV; ++l) {
                        tmr += trow[l] * adv_mean_r[l * nl + j];
                        tmi += trow[l] * adv_mean_i[l * nl + j];
                    }
                    adv_next_tr[k * nl + j] = (otr[k * nl + j] + two_dt * (rtr[k * nl + j] - tmr)) / mt_row[j];
                    adv_next_ti[k * nl + j] = (oti[k * nl + j] + two_dt * (rti[k * nl + j] - tmi)) / mt_row[j];
                    adv_next_qr[k * nl + j] = (oqr[k * nl + j] + two_dt * rqr[k * nl + j]) / tq_row[j];
                    adv_next_qi[k * nl + j] = (oqi[k * nl + j] + two_dt * rqi[k * nl + j]) / tq_row[j];
                }
            }
            // next_p
            double* np_outr = spec_1l.re.data() + off_m;
            double* np_outi = spec_1l.im.data() + off_m;
            for (int j = 0; j < nl; ++j) {
                double dsr = 0.0, dsi = 0.0;
                for (int k = 0; k < NLEV; ++k) {
                    dsr += DS[k] * adv_mean_r[k * nl + j];
                    dsi += DS[k] * adv_mean_i[k * nl + j];
                }
                np_outr[j] = opr[j] + two_dt * (rpr[j] - dsr);
                np_outi[j] = opi[j] + two_dt * (rpi[j] - dsi);
            }
            // Vertical diffusion:
            // wind (z, d) only for j >= max(0, 2 - m)
            int j_start = std::max(0, 2 - m);
            double* nzr = spec_buf[0].re.data() + off_m * NLEV;
            double* nzi = spec_buf[0].im.data() + off_m * NLEV;
            double* ndr = spec_buf[1].re.data() + off_m * NLEV;
            double* ndi = spec_buf[1].im.data() + off_m * NLEV;
            double* ntr = spec_buf[2].re.data() + off_m * NLEV;
            double* nti = spec_buf[2].im.data() + off_m * NLEV;
            double* nqr = spec_buf[3].re.data() + off_m * NLEV;
            double* nqi = spec_buf[3].im.data() + off_m * NLEV;

            for (int k = 0; k < NLEV; ++k) {
                for (int j = 0; j < j_start; ++j) {
                    nzr[k * nl + j] = adv_next_zr[k * nl + j];
                    nzi[k * nl + j] = adv_next_zi[k * nl + j];
                    ndr[k * nl + j] = adv_next_dr[k * nl + j];
                    ndi[k * nl + j] = adv_next_di[k * nl + j];
                }
                const double* dz_row = dte.diff[0].data() + k * NLEV;
                const double* dd_row = dte.diff[1].data() + k * NLEV;
                const double* dt_row = dte.diff[2].data() + k * NLEV;
                const double* dq_row = dte.diff[3].data() + k * NLEV;
                for (int j = j_start; j < nl; ++j) {
                    double szr = 0.0, szi = 0.0, sdr = 0.0, sdi = 0.0;
                    for (int l = 0; l < NLEV; ++l) {
                        szr += dz_row[l] * adv_next_zr[l * nl + j];
                        szi += dz_row[l] * adv_next_zi[l * nl + j];
                        sdr += dd_row[l] * adv_next_dr[l * nl + j];
                        sdi += dd_row[l] * adv_next_di[l * nl + j];
                    }
                    nzr[k * nl + j] = szr;
                    nzi[k * nl + j] = szi;
                    ndr[k * nl + j] = sdr;
                    ndi[k * nl + j] = sdi;
                }
                for (int j = 0; j < nl; ++j) {
                    double str = 0.0, sti = 0.0, sqr = 0.0, sqi = 0.0;
                    for (int l = 0; l < NLEV; ++l) {
                        str += dt_row[l] * adv_next_tr[l * nl + j];
                        sti += dt_row[l] * adv_next_ti[l * nl + j];
                        sqr += dq_row[l] * adv_next_qr[l * nl + j];
                        sqi += dq_row[l] * adv_next_qi[l * nl + j];
                    }
                    ntr[k * nl + j] = str;
                    nti[k * nl + j] = sti;
                    nqr[k * nl + j] = sqr;
                    nqi[k * nl + j] = sqi;
                }
            }
        };
        if (nthreads_ == 1) {
            for (int m = 0; m < MMAX; ++m) run_adv_m(m);
        } else {
            pool_.parallel_for([&](int tid) {
                for (int m : m_buckets_[tid]) run_adv_m(m);
            });
        }

        // 4. Synthesize updated state -> g_u_new, g_v_new, g_t_new, g_p_new, g_q_new
        wind_3d(spec_buf[0], spec_buf[1], NLEV, g_u_new.data(), g_v_new.data());
        synthesis_3d(spec_buf[2], NLEV, g_t_new.data());
        synthesis_3d(spec_buf[3], NLEV, g_q_new.data());
        synthesis_3d(spec_1l, 1, g_tmp2d.data());
        for (int i = 0; i < NGRID; ++i) {
            g_p_new[i] = std::exp(logp[i] + g_tmp2d[i]) - bp[i];
        }

        // 4b. NMDCOR corrections on the new A state only (dstep-2.F:162-185):
        // OTPDIF then OQPDIF then OFRICH; the time-filtered previous state
        // below is untouched.  OFRICH sees the OTPDIF-updated temperature and
        // the unmodified new-time grid winds/spectral vor/div.
        if (OTPDIF) cordif_apply(g_t_new.data(), rate_t, dt);
        if (OQPDIF) cordif_apply(g_q_new.data(), rate_q, dt);
        if (OFRICH) corfrc_apply(g_t_new.data(), g_u_new.data(), g_v_new.data(), dt);

        // 5. Robert-Asselin time filter on `b` if !startup
        if (!startup) {
            double beta_f = TFIL / (1.0 - TFIL);
            double alpha_f = 1.0 - beta_f;
            auto run_ra = [&](size_t i0, size_t i1) {
                for (size_t i = i0; i < i1; ++i) {
                    bu_s[i] = beta_f * bu_s[i] + alpha_f * au[i];
                    bv_s[i] = beta_f * bv_s[i] + alpha_f * av[i];
                    bt_s[i] = beta_f * bt_s[i] + alpha_f * at[i];
                    bq_s[i] = beta_f * bq_s[i] + alpha_f * aq[i];
                }
            };
            if (nthreads_ == 1) {
                run_ra(0, NGRID3D);
            } else {
                pool_.parallel_for([&](int tid) {
                    size_t i0 = (static_cast<size_t>(NGRID3D) * tid) / nthreads_;
                    size_t i1 = (static_cast<size_t>(NGRID3D) * (tid + 1)) / nthreads_;
                    run_ra(i0, i1);
                });
            }
            for (size_t i = 0; i < NGRID; ++i) {
                bp_s[i] = beta_f * bp_s[i] + alpha_f * ap[i];
            }
        }
    }

    // Python-callable single step: returns (new_tuple, prev_tuple, omega)
    nb::tuple step(
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> au,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> av,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> at,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> ap,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> aq,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bu_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bv_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bt_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bp_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bq_in,
        double dt, bool use_forcing, bool startup
    ) {
        const double* au_p = check_arr(au, {NLEV, NLAT, NLON}, "a.u");
        const double* av_p = check_arr(av, {NLEV, NLAT, NLON}, "a.v");
        const double* at_p = check_arr(at, {NLEV, NLAT, NLON}, "a.t");
        const double* ap_p = check_arr(ap, {NLAT, NLON}, "a.p");
        const double* aq_p = check_arr(aq, {NLEV, NLAT, NLON}, "a.q");

        const double* bu_p = check_arr(bu_in, {NLEV, NLAT, NLON}, "b.u");
        const double* bv_p = check_arr(bv_in, {NLEV, NLAT, NLON}, "b.v");
        const double* bt_p = check_arr(bt_in, {NLEV, NLAT, NLON}, "b.t");
        const double* bp_p = check_arr(bp_in, {NLAT, NLON}, "b.p");
        const double* bq_p = check_arr(bq_in, {NLEV, NLAT, NLON}, "b.q");

        std::memcpy(prev_u.data(), bu_p, NGRID3D * sizeof(double));
        std::memcpy(prev_v.data(), bv_p, NGRID3D * sizeof(double));
        std::memcpy(prev_t.data(), bt_p, NGRID3D * sizeof(double));
        std::memcpy(prev_p.data(), bp_p, NGRID * sizeof(double));
        std::memcpy(prev_q.data(), bq_p, NGRID3D * sizeof(double));

        step_internal(
            au_p, av_p, at_p, ap_p, aq_p,
            prev_u.data(), prev_v.data(), prev_t.data(), prev_p.data(), prev_q.data(),
            dt, use_forcing, startup
        );

        auto make_3d = [](const std::vector<double>& src) {
            double* data = new double[NGRID3D];
            std::memcpy(data, src.data(), NGRID3D * sizeof(double));
            nb::capsule owner(data, [](void* p) noexcept { delete[] static_cast<double*>(p); });
            return nb::ndarray<nb::numpy, double, nb::shape<NLEV, NLAT, NLON>>(
                data, {NLEV, NLAT, NLON}, owner);
        };
        auto make_2d = [](const std::vector<double>& src) {
            double* data = new double[NGRID];
            std::memcpy(data, src.data(), NGRID * sizeof(double));
            nb::capsule owner(data, [](void* p) noexcept { delete[] static_cast<double*>(p); });
            return nb::ndarray<nb::numpy, double, nb::shape<NLAT, NLON>>(
                data, {NLAT, NLON}, owner);
        };

        nb::tuple new_state = nb::make_tuple(
            make_3d(g_u_new), make_3d(g_v_new), make_3d(g_t_new),
            make_2d(g_p_new), make_3d(g_q_new)
        );
        nb::tuple prev_state = nb::make_tuple(
            make_3d(prev_u), make_3d(prev_v), make_3d(prev_t),
            make_2d(prev_p), make_3d(prev_q)
        );
        return nb::make_tuple(new_state, prev_state, make_3d(g_omega));
    }

    // Advance until a day boundary, stop time, or an uncached time step.
    // Python supplies the implicit matrices and writes each returned segment.
    // Both time slots, the diagnostic sums, and the clock are retained between
    // segments; the step records use the same convention as trajectory().
    static double compute_max_wind(const double* u, const double* v) {
        double max_sq = 0.0;
        for (size_t i = 0; i < NGRID3D; ++i) {
            double sq = u[i] * u[i] + v[i] * v[i];
            if (!std::isfinite(sq)) {
                throw std::runtime_error("nonfinite wind at flat grid index " + std::to_string(i));
            }
            if (sq > max_sq) max_sq = sq;
        }
        double val = std::sqrt(max_sq);
        if (!std::isfinite(val)) {
            throw std::runtime_error("nonfinite wind");
        }
        return val;
    }

    double compute_timestep(double speed, double safer, double nominal,
                            double adjustment_seconds, double boundary, double minimum) const {
        double limit = safer * ER / 42.0 / std::max(speed, 1.0);
        if (limit > nominal || adjustment_seconds <= 0) {
            return nominal;
        }
        int divisor = static_cast<int>(boundary / limit) + 1;
        while (boundary / divisor >= minimum) {
            double candidate = boundary / divisor;
            if (std::abs(std::round(candidate / minimum) * minimum - candidate) < 0.5) {
                return std::max(minimum, candidate);
            }
            divisor += 1;
        }
        return minimum;
    }

    // Run fast-mode segment until:
    // - day boundary completed (i > inistp && (clock + delta) // 86400 > clock // 86400), OR
    // - clock >= stop, OR
    // - a new dt is encountered that is not yet in dt_cache (returns before executing that step!).
    nb::dict run_fast_segment(
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> au_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> av_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> at_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> ap_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> aq_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bu_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bv_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bt_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bp_in,
        nb::ndarray<const double, nb::c_contig, nb::device::cpu> bq_in,
        // Existing sums (or empty if duration == 0)
        nb::object sums_dict,
        nb::dict cfg
    ) {
        auto get_i64 = [&](const char* key) -> int64_t {
            nb::object obj = cfg[key];
            long long v = PyLong_AsLongLong(obj.ptr());
            if (v == -1 && PyErr_Occurred()) {
                throw nb::python_error();
            }
            return static_cast<int64_t>(v);
        };
        auto require_finite = [&](const char* key, double value) {
            if (!std::isfinite(value)) {
                throw std::runtime_error(
                    std::string("invalid run_fast_segment cfg ") + key +
                    ": expected finite value, got " + std::to_string(value));
            }
        };
        auto require_positive = [&](const char* key, double value) {
            if (!std::isfinite(value) || value <= 0.0) {
                throw std::runtime_error(
                    std::string("invalid run_fast_segment cfg ") + key +
                    ": expected finite positive value, got " +
                    std::to_string(value));
            }
        };
        // Parse and validate every config value before touching state arrays,
        // cached sums, or entering the integration loop.
        int64_t duration = get_i64("duration");
        int64_t last = get_i64("last");
        int64_t clock = get_i64("clock");
        int64_t step = get_i64("step");
        int64_t last_check = get_i64("last_check");
        double dt = nb::cast<double>(cfg["dt"]);
        int64_t stop_limit = get_i64("stop");
        int64_t clock_offset = get_i64("clock_offset");
        bool has_force_end = nb::cast<bool>(cfg["has_force_end"]);
        double force_end = nb::cast<double>(cfg["force_end"]);
        bool monitor = nb::cast<bool>(cfg["monitor"]);
        int inistp = static_cast<int>(get_i64("inistp"));
        double safer = nb::cast<double>(cfg["safer"]);
        double nominal = nb::cast<double>(cfg["nominal"]);
        double interval_sec = nb::cast<double>(cfg["interval_sec"]);
        double boundary = nb::cast<double>(cfg["boundary"]);
        double minimum = nb::cast<double>(cfg["minimum"]);
        require_positive("dt", dt);
        require_positive("safer", safer);
        require_positive("nominal", nominal);
        require_finite("interval_sec", interval_sec);
        require_positive("boundary", boundary);
        require_positive("minimum", minimum);
        if (boundary < minimum) {
            throw std::runtime_error(
                "invalid run_fast_segment cfg boundary: expected >= minimum (" +
                std::to_string(minimum) + "), got " + std::to_string(boundary));
        }
        if (has_force_end) {
            require_finite("force_end", force_end);
        }
        if (inistp < 0) {
            throw std::runtime_error(
                "invalid run_fast_segment cfg inistp: expected >= 0, got " +
                std::to_string(inistp));
        }
        std::memcpy(cur_u.data(), check_arr(au_in, {NLEV, NLAT, NLON}, "a.u"), NGRID3D * sizeof(double));
        std::memcpy(cur_v.data(), check_arr(av_in, {NLEV, NLAT, NLON}, "a.v"), NGRID3D * sizeof(double));
        std::memcpy(cur_t.data(), check_arr(at_in, {NLEV, NLAT, NLON}, "a.t"), NGRID3D * sizeof(double));
        std::memcpy(cur_p.data(), check_arr(ap_in, {NLAT, NLON}, "a.p"), NGRID * sizeof(double));
        std::memcpy(cur_q.data(), check_arr(aq_in, {NLEV, NLAT, NLON}, "a.q"), NGRID3D * sizeof(double));

        std::memcpy(prev_u.data(), check_arr(bu_in, {NLEV, NLAT, NLON}, "b.u"), NGRID3D * sizeof(double));
        std::memcpy(prev_v.data(), check_arr(bv_in, {NLEV, NLAT, NLON}, "b.v"), NGRID3D * sizeof(double));
        std::memcpy(prev_t.data(), check_arr(bt_in, {NLEV, NLAT, NLON}, "b.t"), NGRID3D * sizeof(double));
        std::memcpy(prev_p.data(), check_arr(bp_in, {NLAT, NLON}, "b.p"), NGRID * sizeof(double));
        std::memcpy(prev_q.data(), check_arr(bq_in, {NLEV, NLAT, NLON}, "b.q"), NGRID3D * sizeof(double));

        bool has_sums = false;
        if (!sums_dict.is_none()) {
            nb::dict sd = nb::cast<nb::dict>(sums_dict);
            if (sd.size() > 0) {
                has_sums = true;
                auto load_sum = [&](const char* k, std::vector<double>& dst, size_t n) {
                    auto arr = nb::cast<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>(sd[k]);
                    std::memcpy(dst.data(), arr.data(), n * sizeof(double));
                };
                load_sum("u", sum_u, NGRID3D);
                load_sum("v", sum_v, NGRID3D);
                load_sum("t", sum_t, NGRID3D);
                load_sum("p", sum_p, NGRID);
                load_sum("q", sum_q, NGRID3D);
                load_sum("w", sum_w, NGRID3D);
                load_sum("bu", sum_bu, NGRID3D);
                load_sum("bv", sum_bv, NGRID3D);
            }
        }
        if (!has_sums) {
            std::fill(sum_u.begin(), sum_u.end(), 0.0);
            std::fill(sum_v.begin(), sum_v.end(), 0.0);
            std::fill(sum_t.begin(), sum_t.end(), 0.0);
            std::fill(sum_p.begin(), sum_p.end(), 0.0);
            std::fill(sum_q.begin(), sum_q.end(), 0.0);
            std::fill(sum_w.begin(), sum_w.end(), 0.0);
            std::fill(sum_bu.begin(), sum_bu.end(), 0.0);
            std::fill(sum_bv.begin(), sum_bv.end(), 0.0);
        }

        nb::list step_records;
        bool day_done = false;
        double need_dt = -1.0;
        long long completed_day = 0;
        long long last_delta = 0;
        long long last_step_clock = clock;

        while (clock < stop_limit) {
            long long next_step = step + 1;
            bool check = (clock == 0) || (interval_sec > 0 && std::floor((clock + clock_offset) / interval_sec) != last_check);
            double max_wind = -1.0;
            double cand_dt = dt;
            long long cand_last_check = last_check;

            if (check || monitor) {
                max_wind = compute_max_wind(cur_u.data(), cur_v.data());
            }
            if (check) {
                cand_dt = compute_timestep(max_wind, safer, nominal, interval_sec, boundary, minimum);
                if (interval_sec > 0) {
                    cand_last_check = static_cast<int64_t>(std::floor((clock + clock_offset) / interval_sec));
                }
            }

            bool startup = (next_step <= inistp);
            double delta_f = startup
                ? (cand_dt / static_cast<double>(1LL << (inistp - static_cast<int>(next_step) + 1)))
                : static_cast<double>(std::min<long long>(static_cast<long long>(std::floor(cand_dt + 0.5)), stop_limit - clock));

            if (delta_f <= 0.0) {
                throw std::runtime_error("non-positive delta_f in run_fast_segment");
            }
            if (!has_dt(delta_f)) {
                need_dt = delta_f;
                break;
            }

            // Commit step state updates
            step = next_step;
            dt = cand_dt;
            last_check = cand_last_check;
            bool use_forcing = (!has_force_end) || (static_cast<double>(clock) <= force_end);

            // Accumulate bu, bv BEFORE step_internal blends prev_u, prev_v in-place!
            long long d_clock = clock - last;
            if (clock > last) {
                double w_dt = static_cast<double>(d_clock);
                if (nthreads_ == 1) {
                    for (size_t i = 0; i < NGRID3D; ++i) {
                        sum_bu[i] += prev_u[i] * w_dt;
                        sum_bv[i] += prev_v[i] * w_dt;
                    }
                } else {
                    pool_.parallel_for([&](int tid) {
                        size_t i0 = (static_cast<size_t>(NGRID3D) * tid) / nthreads_;
                        size_t i1 = (static_cast<size_t>(NGRID3D) * (tid + 1)) / nthreads_;
                        for (size_t i = i0; i < i1; ++i) {
                            sum_bu[i] += prev_u[i] * w_dt;
                            sum_bv[i] += prev_v[i] * w_dt;
                        }
                    });
                }
            }

            step_internal(
                cur_u.data(), cur_v.data(), cur_t.data(), cur_p.data(), cur_q.data(),
                prev_u.data(), prev_v.data(), prev_t.data(), prev_p.data(), prev_q.data(),
                delta_f, use_forcing, startup
            );

            // Accumulate u, v, t, p, q, w (cur_* is still `a`, g_omega is `w`)
            duration += d_clock;
            if (clock > last) {
                double w_dt = static_cast<double>(d_clock);
                if (nthreads_ == 1) {
                    for (size_t i = 0; i < NGRID3D; ++i) {
                        sum_u[i] += cur_u[i] * w_dt;
                        sum_v[i] += cur_v[i] * w_dt;
                        sum_t[i] += cur_t[i] * w_dt;
                        sum_q[i] += cur_q[i] * w_dt;
                        sum_w[i] += g_omega[i] * w_dt;
                    }
                } else {
                    pool_.parallel_for([&](int tid) {
                        size_t i0 = (static_cast<size_t>(NGRID3D) * tid) / nthreads_;
                        size_t i1 = (static_cast<size_t>(NGRID3D) * (tid + 1)) / nthreads_;
                        for (size_t i = i0; i < i1; ++i) {
                            sum_u[i] += cur_u[i] * w_dt;
                            sum_v[i] += cur_v[i] * w_dt;
                            sum_t[i] += cur_t[i] * w_dt;
                            sum_q[i] += cur_q[i] * w_dt;
                            sum_w[i] += g_omega[i] * w_dt;
                        }
                    });
                }
                for (size_t i = 0; i < NGRID; ++i) {
                    sum_p[i] += cur_p[i] * w_dt;
                }
            }
            last = clock;

            // Record step for steps.csv
            if (max_wind >= 0.0) {
                step_records.append(nb::make_tuple(step, clock, delta_f, max_wind));
            } else {
                step_records.append(nb::make_tuple(step, clock, delta_f, nb::none()));
            }

            // Advance cur = new
            std::swap(cur_u, g_u_new);
            std::swap(cur_v, g_v_new);
            std::swap(cur_t, g_t_new);
            std::swap(cur_p, g_p_new);
            std::swap(cur_q, g_q_new);

            // Non-startup deltas are rounded down to whole seconds above.
            // Startup deltas may be fractional, but startup never advances the
            // clock (next_clock = clock), and last_delta is overwritten by a
            // later non-startup step before day/checkpoint handling.
            long long delta_int = static_cast<long long>(delta_f);
            if (!startup && static_cast<double>(delta_int) != delta_f) {
                throw std::runtime_error(
                    "run_fast_segment requires integer-second delta_f outside startup");
            }
            long long next_clock = (!startup) ? (clock + delta_int) : clock;
            long long day = (clock + delta_int) / 86400;
            bool is_day_end = (!startup) && (day > (clock / 86400));

            last_step_clock = clock;
            last_delta = delta_int;
            clock = next_clock;

            if (is_day_end) {
                day_done = true;
                completed_day = day;
                break;
            }
            if (clock >= stop_limit) {
                break;
            }
        }
        if (clock < stop_limit && !day_done && need_dt < 0.0) {
            throw std::runtime_error(
                "run_fast_segment exited loop unexpectedly: clock=" + std::to_string(clock) +
                " stop=" + std::to_string(stop_limit)
            );
        }

        auto make_3d = [](const std::vector<double>& src) {
            double* data = new double[NGRID3D];
            std::memcpy(data, src.data(), NGRID3D * sizeof(double));
            nb::capsule owner(data, [](void* p) noexcept { delete[] static_cast<double*>(p); });
            return nb::ndarray<nb::numpy, double, nb::shape<NLEV, NLAT, NLON>>(
                data, {NLEV, NLAT, NLON}, owner);
        };
        auto make_2d = [](const std::vector<double>& src) {
            double* data = new double[NGRID];
            std::memcpy(data, src.data(), NGRID * sizeof(double));
            nb::capsule owner(data, [](void* p) noexcept { delete[] static_cast<double*>(p); });
            return nb::ndarray<nb::numpy, double, nb::shape<NLAT, NLON>>(
                data, {NLAT, NLON}, owner);
        };

        nb::dict sums_out;
        if (duration > 0 || has_sums) {
            sums_out["u"] = make_3d(sum_u);
            sums_out["v"] = make_3d(sum_v);
            sums_out["t"] = make_3d(sum_t);
            sums_out["p"] = make_2d(sum_p);
            sums_out["q"] = make_3d(sum_q);
            sums_out["w"] = make_3d(sum_w);
            sums_out["bu"] = make_3d(sum_bu);
            sums_out["bv"] = make_3d(sum_bv);
        }

        nb::dict res;
        res["a"] = nb::make_tuple(make_3d(cur_u), make_3d(cur_v), make_3d(cur_t),
                                  make_2d(cur_p), make_3d(cur_q));
        res["b"] = nb::make_tuple(make_3d(prev_u), make_3d(prev_v), make_3d(prev_t),
                                  make_2d(prev_p), make_3d(prev_q));
        res["sums"] = sums_out;
        res["duration"] = duration;
        res["last"] = last;
        res["clock"] = clock;
        res["step"] = step;
        res["last_check"] = last_check;
        res["dt"] = dt;
        res["steps"] = step_records;
        res["day_done"] = day_done;
        res["completed_day"] = completed_day;
        res["need_dt"] = need_dt;
        res["last_step_clock"] = last_step_clock;
        res["last_delta"] = last_delta;
        return res;
    }
};

NB_MODULE(_core, m) {
    m.doc() = "python-lbm (python_lbm) C++ native acceleration kernel (nanobind + pocketfft)";
    m.attr("__version__") = "0.1.0";
#ifdef __clang__
    m.attr("compiler") = "clang " __clang_version__;
#elif defined(__GNUC__)
    m.attr("compiler") = "gcc " __VERSION__;
#elif defined(_MSC_VER)
    m.attr("compiler") = "msvc";
#else
    m.attr("compiler") = "unknown";
#endif

    nb::class_<NativeStepper>(m, "NativeStepper")
        .def(nb::init<
            double, double, double, double,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            nb::ndarray<const double, nb::c_contig, nb::device::cpu>,
            std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>,
            std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>,
            std::vector<nb::ndarray<const double, nb::c_contig, nb::device::cpu>>,
            int,
            double,
            bool,
            bool,
            bool
        >(),
             nb::arg("cp"), nb::arg("g"), nb::arg("epsvt"), nb::arg("tfil"),
             nb::arg("ds"), nb::arg("half"), nb::arg("sig"), nb::arg("sigdiff"),
             nb::arg("atf"), nb::arg("btf"), nb::arg("alpha"), nb::arg("beta"),
             nb::arg("skappa"), nb::arg("ww"),
             nb::arg("bp"), nb::arg("logp"), nb::arg("bt"), nb::arg("bq"),
             nb::arg("bu"), nb::arg("bv"), nb::arg("bx"), nb::arg("by"),
             nb::arg("bd"), nb::arg("absolute"), nb::arg("tv"), nb::arg("tvbar"),
             nb::arg("btbar"), nb::arg("bf_sd"), nb::arg("bf_of"),
             nb::arg("gg"), nb::arg("tmtx"), nb::arg("whmtx"), nb::arg("gcmtx"),
             nb::arg("rz"), nb::arg("rd"), nb::arg("rt"), nb::arg("rq"),
             nb::arg("diff"), nb::arg("weights"),
             nb::arg("basis"), nb::arg("dx_imag"), nb::arg("dy_real"),
             nb::arg("nthreads") = 0,
             nb::arg("er") = 6370000.0,
             nb::arg("otpdif") = false,
             nb::arg("oqpdif") = false,
             nb::arg("ofrich") = false)
        .def_prop_ro("nthreads", [](const NativeStepper& s) { return s.nthreads_; })
        .def("set_forcing", &NativeStepper::set_forcing,
             nb::arg("fv").none(), nb::arg("fd").none(), nb::arg("ft").none(),
             nb::arg("fp").none(), nb::arg("fq").none())
        .def("register_dt_matrices", &NativeStepper::register_dt_matrices)
        .def("has_dt", &NativeStepper::has_dt)
        .def("step", &NativeStepper::step)
        .def("run_fast_segment", &NativeStepper::run_fast_segment,
             nb::arg("au"), nb::arg("av"), nb::arg("at"), nb::arg("ap"), nb::arg("aq"),
             nb::arg("bu"), nb::arg("bv"), nb::arg("bt"), nb::arg("bp"), nb::arg("bq"),
             nb::arg("sums").none(), nb::arg("cfg"));
}

} // namespace
