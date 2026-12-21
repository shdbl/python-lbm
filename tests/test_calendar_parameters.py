"""Tests for the calendar policy and PERPET date/time configuration vectors.

The vectors in ``calendar-test-vectors.json`` were transcribed from the
original T42L20 calendar program's outputs by scenario and case.  They cover
the NMCALN and NMTIME.PERPET fields, including default/auto calendar modes,
non-standard clock ratios, perpetual dates and unsupported combinations.

Vector classes:
- ``must_match`` cases assert ``expected_result == original``.
- ``quirk_not_promised``, ``deferred_unsupported``,
  ``control_no_assertion`` and ``undefined_not_promised`` keep the original
  values for documentation and diagnostics; an unsupported gap is not treated
  as a failure and no tolerance is changed.

The baseline Proleptic Gregorian behavior of ``python_lbm.calendar`` is
asserted separately.  Strategy-calendar cases are skipped automatically when
the corresponding policy API is not available.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from python_lbm import calendar as base_calendar
from python_lbm.calendar import add, date, integration_seconds, seconds, shift, stamp, unpack
from python_lbm.config import ConfigError, validate_config

HERE = Path(__file__).resolve().parent
VECTORS_PATH = HERE / "calendar-test-vectors.json"
VECTORS_DOC = json.loads(VECTORS_PATH.read_text(encoding="utf8"))
VECTORS = VECTORS_DOC["vectors"]
BY_ID = {vector["id"]: vector for vector in VECTORS}

FIELDS = [
    "NMCALN.OAUTO", "NMCALN.OGREGO", "NMCALN.OIDEAL", "NMCALN.IDAYMO",
    "NMCALN.IMONYR", "NMCALN.OPERPT", "NMCALN.IYRPP", "NMCALN.IMONPP",
    "NMCALN.IDAYPP", "NMCALN.ISECMN", "NMCALN.IMINHR", "NMCALN.IHRDAY",
    "NMTIME.PERPET",
]
NMCALN_KEYS = {
    "oauto", "ogrego", "oideal", "idaymo", "imonyr", "operpt", "iyrpp",
    "imonpp", "idaypp", "isecmn", "iminhr", "ihrday",
}
# 设计决策 D8：非标准时钟暂缓支持；若后续改为支持，改成 "supported"
# 并按 README 说明补充时钟向量测试。
CLOCK_POLICY_MODE = "deferred"

EXPECTED_NA_IDS = {
    "sc09-03", "sc09-05", "sc09-10", "sc09-13", "sc10-06", "ps12-01",
}
EXPECTED_CONTROL_IDS = {"sc09-03", "sc09-05", "sc09-10", "sc09-13", "sc10-06"}
EXPECTED_UNDEFINED_IDS = {"ps12-01"}
EXPECTED_CLASS_COUNTS = {
    "must_match": 149, "quirk_not_promised": 31,
    "deferred_unsupported": 41, "control_no_assertion": 5,
    "undefined_not_promised": 1,
}
EXPECTED_STATUS_COUNTS = {"match": 83, "gap": 138, "na": 6}
VALID_DECISIONS = {
    "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10", "D11",
}


# ---------------------------------------------------------------------------
# 特性探测 & 适配器
# ---------------------------------------------------------------------------
def _minimal_section(calendar=None, **extra):
    """构造当前 config._validate_integrate 能接受的最小 integrate 段。"""
    section = {"out": "out", "duration": 48, "duration_unit": "HOUR"}
    section.update(extra)
    if calendar is not None:
        section["calendar"] = calendar
    return section


def _calendar_config_supported():
    try:
        validate_config({"integrate": _minimal_section(calendar={})}, "run")
    except ConfigError:
        return False
    return True


def _policy_class():
    cls = getattr(base_calendar, "CalendarPolicy", None)
    if cls is not None:
        return cls
    # CalendarPolicy 放在独立模块中也能自动探测。
    try:
        from python_lbm import calendar_policy
    except Exception:
        return None
    return getattr(calendar_policy, "CalendarPolicy", None)


CALENDAR_CONFIG_SUPPORTED = _calendar_config_supported()
POLICY_CLASS = _policy_class()
POLICY_READY = CALENDAR_CONFIG_SUPPORTED and POLICY_CLASS is not None
SKIP_POLICY = "integrate.calendar + CalendarPolicy 尚未实现；实现后本组自动激活"


def _policy_integrate(vector):
    """从向量取 CalendarPolicy 的最小输入：calendar + perpet（其余键由策略层忽略）。"""
    integrate = vector["python_planned_api"]["config"]["integrate"]
    minimal = {"calendar": dict(integrate.get("calendar", {}))}
    if "perpet" in integrate:
        minimal["perpet"] = integrate["perpet"]
    return minimal


def _build_policy(integrate_section):
    cls = _policy_class()
    if cls is None:
        raise unittest.SkipTest("CalendarPolicy API 尚未实现")
    if not hasattr(cls, "from_config"):
        raise unittest.SkipTest("CalendarPolicy.from_config 尚未实现；请适配 _build_policy")
    return cls.from_config(dict(integrate_section))


_POLICY_CACHE = {}


def _policy_for(vector):
    integrate = _policy_integrate(vector)
    key = json.dumps(integrate, sort_keys=True)
    if key not in _POLICY_CACHE:
        _POLICY_CACHE[key] = _build_policy(integrate)
    return _POLICY_CACHE[key]


def _six(value):
    """把 CalendarPolicy 返回的日期归一为 [y,m,d,h,mi,s] 六元整数列表。"""
    if hasattr(value, "year"):
        return [int(value.year), int(value.month), int(value.day),
                int(value.hour), int(value.minute), int(value.second)]
    result = [int(item) for item in list(value)[:6]]
    if len(result) != 6:
        raise AssertionError(f"expected 6 date components, got {value!r}")
    return result


def _three(value):
    if hasattr(value, "year"):
        return [int(value.year), int(value.month), int(value.day)]
    items = [int(item) for item in list(value)]
    if len(items) < 3:
        raise AssertionError(f"expected at least 3 date components, got {value!r}")
    return items[:3]


def _format_cc6(date6):
    y, m, d, h, mi, s = _six(date6)
    return f"{y:04d}/{m:02d}/{d:02d}-{h:02d}:{mi:02d}:{s:02d}"


def _format_cc(policy, date6):
    formatter = getattr(policy, "format_cc", None)
    if formatter is None:
        return _format_cc6(date6)
    return formatter(_six(date6))


def _seconds_attr(policy, name):
    """兼容 CalendarPolicy 把 seconds_per_* 写成属性或方法两种实现。"""
    value = getattr(policy, name)
    return value() if callable(value) else value


def _policy_output(op, args, policy):
    """把 probe_ops 的 9 种操作映射到 CalendarPolicy 方法。

    这是测试适配器：若方法名/返回类型不同，只改本函数（及 _six/_three）。
    """
    if op == "meta":
        y, m = args[0], args[1]
        return {
            "ndaymo": policy.days_in_month(y, m),
            "ndayyr": policy.days_in_year(y),
            "nmonyr": policy.months_in_year(y),
            "nsecdy": _seconds_attr(policy, "seconds_per_day"),
            "nsecmi": _seconds_attr(policy, "seconds_per_minute"),
            "nsechr": _seconds_attr(policy, "seconds_per_hour"),
        }
    if op == "ym2dd":
        y, m, d = args[0], args[1], args[2]
        idays = policy.serial_from_date(y, m, d)
        return {
            "idays": idays,
            "idaysy": idays - policy.serial_from_date(y, 1, 1) + 1,
            "cdd2ym": _three(policy.date_from_serial(idays)),
        }
    if op == "dd2ym":
        serial = args[0]
        dsec = (serial - 1) * _seconds_attr(policy, "seconds_per_day")
        return {
            "idays": serial,
            "dsec": dsec,
            "date_roundtrip": _six(policy.date_from_seconds(dsec)),
            "cdd2ym": _three(policy.date_from_serial(serial)),
        }
    if op == "yh2ss":
        dsec = policy.seconds_from_date(list(args[:6]))
        return {"dsec": dsec, "date_roundtrip": _six(policy.date_from_seconds(dsec))}
    if op == "adv":
        dsec = policy.seconds_from_date(list(args[:6]))
        dseca = policy.advance(dsec, args[6], args[7])
        real = policy.date_from_seconds(dseca, apply_perpetual=False)
        return {
            "dsec": dsec,
            "dseca": dseca,
            "diff": dseca - dsec,
            "date_roundtrip": _six(policy.date_from_seconds(dseca)),
            "cc": _format_cc(policy, real),
        }
    if op == "x2ss":
        base = policy.seconds_from_date(list(args[:6]))
        return {"dtime": policy.advance(base, args[6], args[7]) - base}
    if op == "hm":
        sec_min = _seconds_attr(policy, "seconds_per_minute")
        sec_hr = _seconds_attr(policy, "seconds_per_hour")
        rsec = args[0] * sec_hr + args[1] * sec_min + args[2]
        hour, rem = divmod(rsec, sec_hr)
        minute, second = divmod(rem, sec_min)
        return {"rsec": rsec, "h": int(hour), "m": int(minute), "s": second}
    if op == "cc":
        dsec = policy.seconds_from_date(list(args[:6]))
        real = policy.date_from_seconds(dsec, apply_perpetual=False)
        return {
            "cc": _format_cc(policy, real),
            "date_roundtrip": _six(policy.date_from_seconds(dsec)),
        }
    if op == "perp":
        raise unittest.SkipTest("PERP 控制操作由状态适配器覆盖；无状态向量测试跳过")
    raise AssertionError(f"unsupported calendar op {op!r}")


# ---------------------------------------------------------------------------
# 1. 既有 Proleptic Gregorian 基线：必须保持不变（始终运行）
# ---------------------------------------------------------------------------
class BaselineProlepticGregorianTests(unittest.TestCase):
    def test_module_default_calendar_unchanged(self):
        # tests/test_legacy_options.py:33-34 的既有基线
        self.assertEqual(stamp(date([0, 1, 32, 12, 0, 0])), "00000201 120000")
        # tests/test_time_parameters.py:30 的 year 0 案例
        origin = date([0, 12, 1, 0, 0, 0])
        delta = integration_seconds(origin, duration=2, duration_unit="MON")
        self.assertEqual(unpack(add(origin, delta)), [1, 2, 1, 0, 0, 0])
        # 显式 Gregorian + 标准时钟的既有基线
        self.assertEqual(
            integration_seconds(date([2001, 12, 31, 0, 0, 0]), duration=24,
                                duration_unit="HOUR", end_date=[2001, 1, 1, 0, 0, 0]),
            86400,
        )
        self.assertEqual(
            unpack(shift(date([2000, 1, 31, 6, 0, 0]), 1, "MON")),
            [2000, 3, 2, 6, 0, 0],
        )

    def test_existing_integration_seconds_matches_ps05_ps06_ps07_ps11(self):
        """DUR>=0 覆盖 END、DUR=0、MON/YEAR、子日 HOUR 的当前语义基线。

        注意：ps06 的 duration=0 当前只有语义层 integration_seconds 接受；
        config.py:556-561 仍拒绝 duration=0/非整日（决策 D10）。
        """
        for vid in ("ps05-01", "ps06-01", "ps07-01", "ps11-01"):
            vector = BY_ID[vid]
            integrate = vector["python_planned_api"]["config"]["integrate"]
            expected = vector["expected_result"]
            origin_value = integrate["start_date"]
            with self.subTest(vector=vid):
                tstart = seconds(date([0, 1, 1, 0, 0, 0]), date(origin_value))
                delta = integration_seconds(
                    date(origin_value),
                    duration=integrate["duration"],
                    duration_unit=integrate["duration_unit"],
                    end_date=integrate.get("end_date"),
                )
                self.assertEqual(tstart, expected["tstart"])
                self.assertEqual(tstart + delta, expected["tend"])


# ---------------------------------------------------------------------------
# 2. 向量文件完整性（始终运行）
# ---------------------------------------------------------------------------
class VectorIntegrityTests(unittest.TestCase):
    def test_counts_cover_all_227_cases(self):
        self.assertEqual(len(VECTORS), 227)
        self.assertEqual(len({v["scenario"] for v in VECTORS}), 26)
        self.assertEqual(len({v["id"] for v in VECTORS}), 227)
        status_counts = {}
        class_counts = {}
        for vector in VECTORS:
            status_counts[vector["comparison_status"]] = status_counts.get(vector["comparison_status"], 0) + 1
            class_counts[vector["behavior_class"]] = class_counts.get(vector["behavior_class"], 0) + 1
        self.assertEqual(status_counts, EXPECTED_STATUS_COUNTS)
        self.assertEqual(class_counts, EXPECTED_CLASS_COUNTS)
        self.assertEqual(sum(class_counts.values()), 227)

    def test_all_13_fields_covered(self):
        full = {f for v in VECTORS for f in v["fields"]}
        primary = {v["field"] for v in VECTORS}
        self.assertEqual(full, set(FIELDS))
        self.assertEqual(primary, set(FIELDS))
        for vector in VECTORS:
            self.assertIn(vector["field"], vector["fields"])
            self.assertIn(vector["field"], FIELDS)

    def test_na_and_control_classification_is_explicit(self):
        na_ids = {v["id"] for v in VECTORS if v["comparison_status"] == "na"}
        control_ids = {v["id"] for v in VECTORS if v["behavior_class"] == "control_no_assertion"}
        undefined_ids = {v["id"] for v in VECTORS if v["behavior_class"] == "undefined_not_promised"}
        self.assertEqual(na_ids, EXPECTED_NA_IDS)
        self.assertEqual(control_ids, EXPECTED_CONTROL_IDS)
        self.assertEqual(undefined_ids, EXPECTED_UNDEFINED_IDS)
        self.assertEqual(len(na_ids), 6)
        for vid in na_ids:
            vector = BY_ID[vid]
            self.assertIsNone(vector["expected_result"], vid)
            self.assertTrue(vector["comparison_reason"].strip(), vid)

    def test_expected_result_only_for_must_match(self):
        for vector in VECTORS:
            if vector["behavior_class"] == "must_match":
                self.assertEqual(vector["expected_result"], vector["original"], vector["id"])
            else:
                self.assertIsNone(vector["expected_result"], vector["id"])
        self.assertEqual(
            sum(1 for v in VECTORS if v["expected_result"] is not None), 149
        )

    def test_quirk_deferred_and_traceability_metadata(self):
        for vector in VECTORS:
            self.assertTrue(vector["comparison_reason"].strip(), vector["id"])
            self.assertTrue(vector["behavior_class_reason"].strip(), vector["id"])
            self.assertTrue(set(vector["design_decisions"]) <= VALID_DECISIONS, vector["id"])
            self.assertEqual(
                vector["trace"]["source_json_sha256"],
                VECTORS_DOC["source"]["calendar_fortran_json_sha256"],
                vector["id"],
            )
            self.assertTrue(vector["python_planned_api"]["call"].strip(), vector["id"])
            self.assertIsInstance(
                vector["python_planned_api"]["config"]["integrate"]["calendar"], dict
            )
        for vector in VECTORS:
            if vector["behavior_class"] == "quirk_not_promised":
                self.assertTrue(vector["quirk_tags"], vector["id"])
            if vector["behavior_class"] == "deferred_unsupported":
                self.assertIn("D8", vector["design_decisions"], vector["id"])

    def test_stateful_control_dependencies_are_flagged(self):
        stateful_ids = {
            vector["id"] for vector in VECTORS
            if vector["stateful_control_dependency"]
        }
        self.assertEqual(
            stateful_ids,
            {"sc09-04", "sc09-11", "sc09-14", "sc09-15", "sc10-07"},
        )
        for vid in ("sc09-04", "sc09-11", "sc10-07"):
            self.assertEqual(BY_ID[vid]["behavior_class"], "must_match", vid)
        for vid in ("sc09-14", "sc09-15"):
            self.assertEqual(BY_ID[vid]["behavior_class"], "quirk_not_promised", vid)
        for vid in stateful_ids:
            self.assertTrue(BY_ID[vid]["stateful_note"], vid)


# ---------------------------------------------------------------------------
# 3. 配置语义：非法输入显式拒绝 / 暂缓行为（始终运行）
# ---------------------------------------------------------------------------
class ConfigSemanticsTests(unittest.TestCase):
    def test_existing_config_without_calendar_still_valid(self):
        # 省略 calendar 的既有最小配置当前有效；默认策略是 D1 待定项，不在此锁定。
        validate_config({"integrate": _minimal_section()}, "run")

    def test_unknown_calendar_key_is_rejected(self):
        with self.assertRaises(ConfigError):
            validate_config(
                {"integrate": _minimal_section(calendar={"not_a_real_key": 1})}, "run"
            )

    def test_nonpositive_clock_values_are_rejected(self):
        for field in ("isecmn", "iminhr", "ihrday"):
            for value in (0, -1):
                with self.subTest(field=field, value=value), self.assertRaises(ConfigError):
                    validate_config(
                        {"integrate": _minimal_section(calendar={field: value})}, "run"
                    )

    def test_invalid_perpet_is_rejected(self):
        for value in ("bad", [1, 2, 3, 4, 5, "x"]):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                validate_config({"integrate": _minimal_section(perpet=value)}, "run")

    @unittest.skipIf(CLOCK_POLICY_MODE != "deferred",
                     "时钟支持模式已切换为 supported，请按 README 补充时钟策略测试")
    def test_nonstandard_clock_is_explicitly_rejected_when_deferred(self):
        # 设计决策 D8：非标准时钟不得被静默接受后按 86400 计算。
        for field, value in (("isecmn", 30), ("iminhr", 30), ("ihrday", 12)):
            with self.subTest(field=field), self.assertRaises(ConfigError):
                validate_config(
                    {"integrate": _minimal_section(calendar={field: value})}, "run"
                )


# ---------------------------------------------------------------------------
# 4. CalendarPolicy 策略向量测试
# ---------------------------------------------------------------------------
class PolicyVectorMixin:
    def assert_vector_group(self, predicate):
        selected = [
            vector for vector in VECTORS
            if vector["program"] == "caln"
            and vector["behavior_class"] == "must_match"
            and not vector["stateful_control_dependency"]
            and predicate(vector)
        ]
        self.assertTrue(selected, "vector predicate selected nothing")
        for vector in selected:
            with self.subTest(vector=vector["id"]):
                policy = _policy_for(vector)
                result = _policy_output(
                    vector["op"], vector["inputs"]["args"], policy
                )
                self.assertEqual(result, vector["expected_result"])
        return len(selected)


@unittest.skipUnless(POLICY_READY, SKIP_POLICY)
class AutoCalendarPolicyTests(PolicyVectorMixin, unittest.TestCase):
    def test_auto_calendar_thresholds(self):
        policy = _policy_for(BY_ID["sc01-01"])
        self.assertEqual((policy.days_in_month(999, 2), policy.days_in_year(999)), (30, 360))
        self.assertEqual((policy.days_in_month(1200, 2), policy.days_in_year(1200)), (28, 365))
        self.assertEqual((policy.days_in_month(2000, 2), policy.days_in_year(2000)), (29, 366))
        self.assertEqual(_three(policy.date_from_serial(693962)), [1900, 1, 1])

    def test_sc01_must_match_vectors(self):
        self.assertEqual(
            self.assert_vector_group(lambda v: v["scenario"].startswith("sc01")), 37
        )


@unittest.skipUnless(POLICY_READY, SKIP_POLICY)
class ExplicitGregorianPolicyTests(PolicyVectorMixin, unittest.TestCase):
    def test_explicit_gregorian_leap_and_epoch(self):
        policy = _policy_for(BY_ID["sc03-01"])
        self.assertEqual((policy.days_in_month(0, 2), policy.days_in_year(0)), (29, 366))
        self.assertEqual((policy.days_in_month(1900, 2), policy.days_in_year(1900)), (28, 365))
        self.assertEqual((policy.days_in_month(2000, 2), policy.days_in_year(2000)), (29, 366))
        self.assertEqual(policy.serial_from_date(2000, 2, 29), 730545)

    def test_sc03_must_match_vectors(self):
        self.assertEqual(
            self.assert_vector_group(lambda v: v["scenario"].startswith("sc03")), 49
        )


@unittest.skipUnless(POLICY_READY, SKIP_POLICY)
class FlagPrecedencePolicyTests(PolicyVectorMixin, unittest.TestCase):
    def test_ogrego_wins_over_oideal(self):
        policy = _policy_for(BY_ID["sc07-03"])
        self.assertEqual((policy.days_in_month(2000, 2), policy.days_in_year(2000)), (29, 366))
        # months_in_year 的 CMONYR quirk 见 sc07-01/02；不在本断言内。

    def test_sc07_must_match_vectors(self):
        self.assertEqual(
            self.assert_vector_group(lambda v: v["scenario"].startswith("sc07")), 3
        )


@unittest.skipUnless(POLICY_READY, SKIP_POLICY)
class Fixed365PolicyTests(PolicyVectorMixin, unittest.TestCase):
    def test_fixed365_and_epoch(self):
        policy = _policy_for(BY_ID["sc04-01"])
        self.assertEqual((policy.days_in_month(2000, 2), policy.days_in_year(2000)), (28, 365))
        self.assertEqual(policy.serial_from_date(2000, 1, 1), 730001)
        self.assertEqual(_three(policy.date_from_serial(730366)), [2001, 1, 1])

    def test_sc04_and_sc08_must_match_vectors(self):
        self.assertEqual(
            self.assert_vector_group(
                lambda v: v["scenario"].startswith("sc04") or v["scenario"].startswith("sc08")
            ),
            14,
        )


@unittest.skipUnless(POLICY_READY, SKIP_POLICY)
class IdealCalendarPolicyTests(PolicyVectorMixin, unittest.TestCase):
    def test_ideal_default_and_custom(self):
        default = _policy_for(BY_ID["sc05-01"])
        self.assertEqual((default.days_in_month(2000, 2), default.days_in_year(2000)), (30, 360))
        custom = _policy_for(BY_ID["sc06-01"])
        self.assertEqual((custom.days_in_month(2000, 2), custom.days_in_year(2000),
                          custom.months_in_year(2000)), (10, 60, 6))
        self.assertEqual(_three(default.date_from_serial(720000)), [1999, 12, 30])

    def test_sc05_and_sc06_must_match_vectors(self):
        self.assertEqual(
            self.assert_vector_group(
                lambda v: v["scenario"].startswith("sc05") or v["scenario"].startswith("sc06")
            ),
            26,
        )


@unittest.skipUnless(POLICY_READY, SKIP_POLICY)
class PerpetualPolicyTests(PolicyVectorMixin, unittest.TestCase):
    def test_nmcaln_operpt_vectors(self):
        default = _policy_for(BY_ID["sc09-01"])
        result = _policy_output("yh2ss", [2000, 1, 1, 0, 0, 0], default)
        self.assertEqual(result["date_roundtrip"], [0, 3, 21, 0, 0, 0])
        custom = _policy_for(BY_ID["sc10-01"])
        result = _policy_output("yh2ss", [2000, 1, 1, 0, 0, 0], custom)
        self.assertEqual(result["date_roundtrip"], [2000, 2, 29, 0, 0, 0])

    def test_sc09_and_sc10_must_match_vectors(self):
        # 3 个状态依赖案例（sc09-04/11、sc10-07）由紧邻的 test_stateful_must_match_vectors
        # 按 BY_ID 精确重放；CalendarState 状态序列另见
        # tests/test_calendar_policy.py::test_stateful_cperpo_cperpt_and_css2cc_restore。
        self.assertEqual(
            self.assert_vector_group(
                lambda v: v["scenario"].startswith("sc09") or v["scenario"].startswith("sc10")
            ),
            7,
        )

    def test_stateful_must_match_vectors(self):
        from python_lbm.calendar_policy import CalendarState
        actions = {
            "sc09-04": lambda state: state.cperpo(False),
            "sc09-11": lambda state: state.cperpt(2000, 12, 31),
            "sc10-07": lambda state: state.cperpt(0, 3, 21),
        }
        for vid, action in actions.items():
            with self.subTest(vector=vid):
                vector = BY_ID[vid]
                state = CalendarState(_policy_for(vector))
                action(state)
                expected = vector["expected_result"]
                dsec = state.seconds_from_date(vector["inputs"]["args"])
                self.assertEqual(dsec, expected["dsec"])
                self.assertEqual(list(state.date_from_seconds(dsec)),
                                 expected["date_roundtrip"])

    def test_setpar_perpet_vectors_at_policy_date_level(self):
        """覆盖 NMTIME.PERPET 的哨兵、4:6 忽略、覆盖、年份 0 的日期语义。

        这里仅验证 CalendarPolicy.date_from_seconds 的固定/真实日期输出；
        TSTART/TEND 秒数由 DUR/END 逻辑另行覆盖（ps05/06/07/11 已有基线）。
        """
        selected = [
            vector for vector in VECTORS
            if vector["program"] == "setpar" and vector["behavior_class"] == "must_match"
        ]
        self.assertEqual(len(selected), 10)
        for vector in selected:
            expected = vector["expected_result"]
            with self.subTest(vector=vector["id"]):
                policy = _policy_for(vector)
                start = policy.date_from_seconds(expected["tstart"])
                end = policy.date_from_seconds(expected["tend"])
                self.assertEqual(_six(start), expected["start_perp"])
                self.assertEqual(_six(end), expected["end_perp"])
                real_start = policy.date_from_seconds(
                    expected["tstart"], apply_perpetual=False
                )
                real_end = policy.date_from_seconds(
                    expected["tend"], apply_perpetual=False
                )
                self.assertEqual(_format_cc6(real_start), expected["start_real"])
                self.assertEqual(_format_cc6(real_end), expected["end_real"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
