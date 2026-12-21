"""NMCALN/NMTIME.PERPET original calendar-policy regressions."""
import unittest

from python_lbm.calendar import (
    CalendarDate, add, bucket, date as legacy_date, integration_seconds,
    parse_stamp, seconds as calendar_seconds, seconds as legacy_seconds,
    shift, stamp, unpack,
)
from python_lbm.calendar_policy import CalendarPolicy, CalendarState


class CalendarPolicyTests(unittest.TestCase):
    def test_defaults_and_perpet_override(self):
        policy = CalendarPolicy.from_config({})
        self.assertTrue(policy.auto)
        self.assertTrue(policy.gregorian)
        self.assertFalse(policy.ideal)
        self.assertEqual((policy.days_per_month, policy.months_per_year), (30, 12))
        self.assertEqual((policy.seconds_per_minute, policy.minutes_per_hour,
                          policy.hours_per_day), (60, 60, 24))
        self.assertFalse(policy.perpetual)
        self.assertEqual(policy.perpet_date, (0, 3, 21))
        override = CalendarPolicy.from_config({
            "calendar": {"operpt": True, "iyrpp": 2000, "imonpp": 2, "idaypp": 29},
            "perpet": [1999, 12, 31, 23, 59, 59],
        })
        self.assertTrue(override.perpetual)
        self.assertEqual(override.perpet_date, (1999, 12, 31))
        self.assertEqual(override.date_from_serial(1), (1999, 12, 31))
        sentinel = CalendarPolicy.from_config({
            "calendar": {"operpt": True, "iyrpp": 2000, "imonpp": 2, "idaypp": 29},
            "perpet": [-1, 1, 1, 0, 0, 0],
        })
        self.assertTrue(sentinel.perpetual)
        self.assertEqual(sentinel.perpet_date, (2000, 2, 29))
        self.assertFalse(CalendarPolicy.from_config(
            {"perpet": [-1, 1, 1, 0, 0, 0]}).perpetual)

    def test_auto_calendar_by_year(self):
        policy = CalendarPolicy()
        years = {0: 360, 999: 360, 1000: 365, 1200: 365, 1600: 365,
                 1899: 365, 1900: 365, 2000: 366, 2001: 365}
        for year, days in years.items():
            with self.subTest(year=year):
                self.assertEqual(policy.days_in_year(year), days)
                self.assertEqual(policy.months_in_year(year), 12)
        for year in (0, 999):
            self.assertEqual(policy.days_in_month(year, 2), 30)
        for year in (1000, 1200, 1600, 1899, 1900, 2001):
            self.assertEqual(policy.days_in_month(year, 2), 28)
        self.assertEqual(policy.days_in_month(2000, 2), 29)

    def test_explicit_calendars_and_month_count_quirk(self):
        gregorian = CalendarPolicy(auto=False, gregorian=True, months_per_year=6)
        self.assertEqual(gregorian.months_in_year(2000), 6)
        self.assertEqual(gregorian.days_in_year(2000), 366)
        self.assertEqual(gregorian.days_in_month(2000, 2), 29)
        precedence = CalendarPolicy(auto=False, gregorian=True, ideal=True)
        self.assertEqual(precedence.days_in_month(2000, 2), 29)
        fixed = CalendarPolicy(auto=False, gregorian=False, ideal=False)
        self.assertEqual(fixed.days_in_year(2000), 365)
        self.assertEqual(fixed.days_in_month(2000, 2), 28)
        ideal = CalendarPolicy(auto=False, gregorian=False, ideal=True,
                               days_per_month=10, months_per_year=6)
        self.assertEqual(ideal.days_in_year(2000), 60)
        self.assertEqual(ideal.days_in_month(2000, 2), 10)
        self.assertEqual(ideal.months_in_year(2000), 6)
        with self.assertRaises(ValueError):
            gregorian.days_in_month(2000, 13)

    def test_explicit_gregorian_matches_legacy_dates(self):
        policy = CalendarPolicy(auto=False, gregorian=True)
        origin = legacy_date([0, 1, 1, 0, 0, 0])
        cases = ([0, 1, 1, 0, 0, 0], [0, 2, 29, 0, 0, 0], [0, 3, 1, 0, 0, 0],
                 [999, 12, 31, 0, 0, 0], [1000, 1, 1, 0, 0, 0],
                 [1200, 2, 29, 0, 0, 0], [1899, 12, 31, 0, 0, 0],
                 [1900, 3, 1, 0, 0, 0], [2000, 2, 29, 0, 0, 0],
                 [2001, 3, 1, 0, 0, 0], [2100, 3, 1, 0, 0, 0])
        for values in cases:
            with self.subTest(values=values):
                when = legacy_date(values)
                serial = (when - origin).days + 1
                self.assertEqual(policy.serial_from_date(*values[:3]), serial)
                self.assertEqual(policy.seconds_from_date(values),
                                 legacy_seconds(origin, when))
                self.assertEqual(policy.date_from_seconds(
                    policy.seconds_from_date(values)), tuple(values))

    def test_auto_serial_thresholds_and_carry_quirks(self):
        policy = CalendarPolicy()
        self.assertEqual(policy.serial_from_date(0, 1, 1), 1)
        self.assertEqual(policy.serial_from_date(999, 12, 30), 360000)
        self.assertEqual(policy.serial_from_date(1000, 1, 1), 365001)
        self.assertEqual(policy.date_from_serial(360000), (999, 12, 30))
        self.assertEqual(policy.date_from_serial(360001), (1000, 1, 1))
        self.assertEqual(policy.date_from_serial(365000), (1000, 1, 0))
        self.assertEqual(policy.date_from_serial(365001), (1000, 1, 1))
        self.assertEqual(policy.serial_from_date(1899, 12, 31), 693500)
        self.assertEqual(policy.date_from_serial(693500), (1900, 1, 0))
        self.assertEqual(policy.serial_from_date(1900, 1, 1), 693962)
        self.assertEqual(policy.date_from_serial(693961), (1899, 12, 31))
        self.assertEqual(policy.date_from_serial(693962), (1900, 1, 1))
        self.assertEqual(policy.days_in_month(1899, 2), 28)
        self.assertEqual(policy.days_in_month(1900, 2), 28)
        self.assertEqual(policy.days_in_month(2000, 2), 29)

    def test_fixed365_and_ideal_month_carry(self):
        fixed = CalendarPolicy(auto=False, gregorian=False, ideal=False)
        self.assertEqual(fixed.serial_from_date(2000, 12, 31), 730365)
        self.assertEqual(fixed.date_from_serial(730365), (2001, 1, 0))
        self.assertEqual(fixed.serial_from_date(2000, 2, 29), 730060)
        self.assertEqual(fixed.date_from_serial(730060), (2000, 3, 1))
        ideal = CalendarPolicy(auto=False, gregorian=False, ideal=True)
        self.assertEqual(ideal.serial_from_date(2000, 2, 31), 720061)
        self.assertEqual(ideal.date_from_serial(720061), (2000, 3, 1))
        six = CalendarPolicy(auto=False, gregorian=False, ideal=True,
                             days_per_month=10, months_per_year=6)
        self.assertEqual(six.serial_from_date(0, 1, 1), 1)
        self.assertEqual(six.serial_from_date(2000, 2, 31), 120041)
        self.assertEqual(six.date_from_serial(120041), (2000, 5, 1))

    def test_clock_units_and_advance(self):
        policy = CalendarPolicy.from_config(
            {"calendar": {"isecmn": 10, "iminhr": 10, "ihrday": 10}})
        self.assertEqual(policy.seconds_per_hour, 100)
        self.assertEqual(policy.seconds_per_day, 1000)
        self.assertEqual(policy.seconds_from_date([0, 1, 1, 0, 0, 0]), 0)
        self.assertEqual(policy.date_from_seconds(0), (0, 1, 1, 0, 0, 0))
        self.assertEqual(policy.advance(0, 1, "DAY"), 1000)
        self.assertEqual(policy.date_from_seconds(1000), (0, 1, 2, 0, 0, 0))
        self.assertEqual(policy.advance(0, 3, "HOUR"), 300)
        self.assertEqual(policy.advance(0, 2, "MIN"), 20)
        self.assertEqual(policy.advance(0, 5, "SEC"), 5)
        for unit in ("day", "UNKNOWN"):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                policy.advance(0, 1, unit)

    def test_perpet_date_real_conversion_and_validation(self):
        policy = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True},
            "perpet": [2000, 12, 31, 23, 59, 59],
        })
        self.assertTrue(policy.perpetual)
        self.assertEqual(policy.perpet_date, (2000, 12, 31))
        start = policy.seconds_from_date([2000, 1, 1, 0, 0, 0])
        self.assertEqual(policy.date_from_seconds(start), (2000, 12, 31, 0, 0, 0))
        self.assertEqual(policy.date_from_seconds(start, apply_perpetual=False),
                         (2000, 1, 1, 0, 0, 0))
        real_serial = policy.serial_from_date(2000, 1, 1)
        self.assertEqual(policy.date_from_serial(real_serial), (2000, 12, 31))
        self.assertEqual(policy.date_from_serial(real_serial, apply_perpetual=False),
                         (2000, 1, 1))
        self.assertEqual(policy.advance(start, 1, "DAY"), start + 86400)
        self.assertEqual(policy.format_cc((2000, 12, 31, 23, 59, 59)),
                         "2000/12/31-23:59:59")
        for section in ({"calendar": {"isecmn": 0}},
                        {"calendar": {"oauto": 1}},
                        {"calendar": {"unknown": True}},
                        {"perpet": [2000, 1, 1]},
                        {"calendar": {"operpt": True, "imonpp": 13}}):
            with self.subTest(section=section), self.assertRaises(ValueError):
                CalendarPolicy.from_config(section)

    def test_integration_seconds_explicit_gregorian(self):
        policy = CalendarPolicy(auto=False, gregorian=True)
        start = [2001, 12, 31, 0, 0, 0]
        self.assertEqual(policy.integration_seconds(start, days=1), 86400)
        self.assertEqual(policy.integration_seconds(
            start, duration=1, duration_unit="MON"), 31 * 86400)
        self.assertEqual(policy.integration_seconds(
            start, duration=1, duration_unit="YEAR"), 365 * 86400)
        self.assertEqual(policy.integration_seconds(
            start, end_date=[2002, 1, 2, 0, 0, 0]), 2 * 86400)
        self.assertEqual(policy.integration_seconds(
            start, duration=48, duration_unit="HOUR"), 2 * 86400)
        with self.assertRaises(ValueError):
            policy.integration_seconds(start, duration=1, duration_unit="day")

    def test_integration_seconds_uses_pre_perpet_tend(self):
        perpet = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True},
            "perpet": [2000, 12, 31, 0, 0, 0],
        })
        start = [2000, 1, 1, 0, 0, 0]
        self.assertEqual(perpet.integration_seconds(
            start, duration=1, duration_unit="MON"), 2678400)
        self.assertEqual(perpet.integration_seconds(
            start, duration=0, duration_unit="MON"), 0)
        self.assertEqual(perpet.integration_seconds(
            start, duration=1, duration_unit="YEAR"), 31622400)
        old_date = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True,
                         "iyrpp": 1999, "imonpp": 6, "idaypp": 15},
            "perpet": [2000, 12, 31, 0, 0, 0],
        })
        self.assertEqual(old_date.integration_seconds(
            start, duration=1, duration_unit="MON"), -14688000)
        # END/negative-DUR path stays unchanged by the TEND branch.
        self.assertEqual(perpet.integration_seconds(
            start, duration=-999, end_date=[2000, 1, 2, 0, 0, 0]), 86400)

    def test_from_config_rejects_unknown_and_nonmapping_inputs(self):
        for section in (None, [], {"calendar": "x"},
                        {"perpetual": [2000, 1, 1, 0, 0, 0], "unknown": 1}):
            with self.subTest(section=section), self.assertRaises(ValueError):
                CalendarPolicy.from_config(section)


class CalendarDateHelperTests(unittest.TestCase):
    def test_explicit_gregorian_helpers_match_legacy(self):
        policy = CalendarPolicy(auto=False, gregorian=True)
        origin = legacy_date([0, 1, 1, 0, 0, 0])
        policy_origin = legacy_date([0, 1, 1, 0, 0, 0], policy)
        self.assertIsInstance(policy_origin, CalendarDate)
        for target in ([0, 2, 29, 0, 0, 0], [1900, 3, 1, 6, 30, 0],
                       [2000, 2, 29, 12, 0, 0], [2001, 3, 1, 0, 0, 0]):
            with self.subTest(target=target):
                old = legacy_date(target)
                new = legacy_date(target, policy)
                self.assertEqual(legacy_seconds(origin, old),
                                 calendar_seconds(policy_origin, new))
                self.assertEqual(unpack(new), unpack(old))
                self.assertEqual(stamp(new), stamp(old))
                self.assertEqual(parse_stamp(stamp(new), policy), new)
                self.assertEqual(unpack(add(policy_origin, 12345)),
                                 unpack(add(origin, 12345)))
        self.assertEqual(integration_seconds(
            legacy_date([2001, 12, 31, 0, 0, 0]),
            duration=48, duration_unit="HOUR"),
            integration_seconds(legacy_date([2001, 12, 31, 0, 0, 0], policy),
                                duration=48, duration_unit="HOUR"))

    def test_auto_360_day_date_arithmetic(self):
        policy = CalendarPolicy()
        origin = legacy_date([0, 1, 1, 0, 0, 0], policy)
        after = add(origin, 30 * 86400)
        self.assertEqual(unpack(after), [0, 2, 1, 0, 0, 0])
        self.assertEqual(calendar_seconds(origin, after), 30 * 86400)
        self.assertEqual(bucket(origin, after, 1, "MON"), 1)
        self.assertEqual(bucket(origin, after, 1, "DAY"), 30)
        self.assertEqual(shift(origin, 1, "MON"), after)
        self.assertEqual(integration_seconds(
            origin, duration=1, duration_unit="MON"), 30 * 86400)
        self.assertEqual((after - origin).days, 30)

    def test_policy_shift_and_bucket_use_calendar(self):
        policy = CalendarPolicy(auto=False, gregorian=False, ideal=False)
        origin = legacy_date([2000, 1, 1, 0, 0, 0], policy)
        end = legacy_date([2000, 3, 1, 0, 0, 0], policy)
        self.assertEqual(bucket(origin, end, 1, "MON"), 2)
        shifted = shift(legacy_date([2000, 1, 31, 0, 0, 0], policy), 1, "MON")
        self.assertEqual(unpack(shifted), [2000, 3, 3, 0, 0, 0])
        with self.assertRaises(ValueError):
            bucket(origin, end, 1, "day")
        with self.assertRaises(ValueError):
            bucket(origin, legacy_date([2000, 1, 2, 0, 0, 0],
                                       CalendarPolicy(auto=False, gregorian=True)),
                   1, "DAY")

    def test_stateful_cperpo_cperpt_and_css2cc_restore(self):
        policy = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True}})
        start = policy.seconds_from_date([2000, 1, 1, 0, 0, 0])
        state = CalendarState(policy)
        self.assertEqual(state.date_from_seconds(start)[:3], (0, 3, 21))
        state.cperpo(False)
        self.assertEqual(state.date_from_seconds(start)[:3], (2000, 1, 1))
        state.cperpo(True)
        self.assertEqual(state.date_from_seconds(start)[:3], (0, 3, 21))
        state.cperpt(2000, 12, 31)
        self.assertEqual(state.date_from_seconds(start)[:3], (2000, 12, 31))
        state.cperpo(False)
        self.assertEqual(state.format_seconds(start), "2000/01/01-00:00:00")
        # CSS2CC unconditionally leaves OOPERZ true (ucaln.F:642-649).
        self.assertTrue(state.ooperz)
        self.assertEqual(state.date_from_seconds(start)[:3], (2000, 12, 31))
        custom = CalendarState(CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True,
                         "iyrpp": 2000, "imonpp": 2, "idaypp": 29}}))
        custom.cperpt(0, 3, 21)
        self.assertEqual(custom.date_from_seconds(start)[:3], (0, 3, 21))
        with self.assertRaises(ValueError):
            state.cperpt(2000, 13, 1)

    def test_stateful_integration_seconds_follows_current_state(self):
        policy = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True}})
        state = CalendarState(policy)
        start = [2000, 1, 1, 0, 0, 0]
        origin = state.seconds_from_date(start)
        before = state.advance(origin, 1, "MON") - origin
        self.assertEqual(state.integration_seconds(
            start, duration=1, duration_unit="MON"), before)
        state.cperpt(2000, 12, 31)
        origin = state.seconds_from_date(start)
        after = state.advance(origin, 1, "MON") - origin
        self.assertEqual(after, 34214400)
        self.assertEqual(state.integration_seconds(
            start, duration=1, duration_unit="MON"), after)
        self.assertEqual(state.effective_policy.integration_seconds(
            start, duration=1, duration_unit="MON"), after)
        # CalendarPolicy keeps the SETPAR pre-CPERPT snapshot semantics.
        self.assertEqual(policy.integration_seconds(
            start, duration=1, duration_unit="MON"), 2678400)

    def test_stateful_integration_seconds_follows_cperpo(self):
        """CPERPO toggles integration_seconds; base policy keeps each config's pre-CPERPT value."""
        configs = (
            ({"calendar": {"oauto": False, "ogrego": True}}, 2678400),
            # operpt=True retains the existing pre-CPERPT fixed-date value.
            ({"calendar": {"oauto": False, "ogrego": True, "operpt": True}},
             -63104313600),
            ({"calendar": {"oauto": False, "ogrego": True},
              "perpet": [2000, 12, 31, 0, 0, 0]}, 2678400),
        )
        start = [2000, 1, 1, 0, 0, 0]
        for config, expected_base in configs:
            with self.subTest(config=config):
                policy = CalendarPolicy.from_config(config)
                base_before = policy.integration_seconds(
                    start, duration=1, duration_unit="MON")
                self.assertEqual(base_before, expected_base)
                state = CalendarState(policy)
                state.cperpt(2000, 12, 31)
                origin = state.seconds_from_date(start)
                self.assertEqual(state.advance(origin, 1, "MON") - origin, 34214400)
                self.assertEqual(state.integration_seconds(
                    start, duration=1, duration_unit="MON"), 34214400)
                self.assertEqual(state.effective_policy.integration_seconds(
                    start, duration=1, duration_unit="MON"), 34214400)
                state.cperpo(False)
                origin = state.seconds_from_date(start)
                self.assertEqual(state.advance(origin, 1, "MON") - origin, 2678400)
                self.assertEqual(state.integration_seconds(
                    start, duration=1, duration_unit="MON"), 2678400)
                self.assertEqual(state.effective_policy.integration_seconds(
                    start, duration=1, duration_unit="MON"), 2678400)
                self.assertFalse(state.effective_policy.perpetual)
                self.assertFalse(state.effective_policy.calendar_perpetual)
                self.assertEqual(
                    state.effective_policy.calendar_perpetual,
                    state.effective_policy.perpetual)
                state.cperpo(True)
                origin = state.seconds_from_date(start)
                self.assertEqual(state.advance(origin, 1, "MON") - origin, 34214400)
                self.assertEqual(state.integration_seconds(
                    start, duration=1, duration_unit="MON"), 34214400)
                self.assertEqual(state.effective_policy.integration_seconds(
                    start, duration=1, duration_unit="MON"), 34214400)
                self.assertTrue(state.effective_policy.calendar_perpetual)
                self.assertEqual(
                    state.effective_policy.calendar_perpetual,
                    state.effective_policy.perpetual)
                # Base CalendarPolicy keeps the SETPAR pre-CPERPT snapshot:
                # normal/perpet 2,678,400 s; operpt=True retains the existing
                # fixed-date value -63,104,313,600 s.
                self.assertEqual(policy.integration_seconds(
                    start, duration=1, duration_unit="MON"), expected_base)

    def test_stateful_advance_interval_due_and_effective_policy(self):
        gregorian = CalendarPolicy(auto=False, gregorian=True)
        state = CalendarState(gregorian)
        origin = state.seconds_from_date([2000, 1, 1, 0, 0, 0])
        february = state.seconds_from_date([2000, 2, 1, 0, 0, 0])
        self.assertEqual(state.advance(origin, 1, "MON"), february)
        self.assertTrue(state.interval_due(
            february, origin, origin, 1, "MON"))
        self.assertEqual(state.date_from_serial(
            state.effective_policy.serial_from_date(2000, 1, 2)),
            (2000, 1, 2))
        self.assertEqual(state.effective_policy, gregorian)
        operpt = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True}})
        fixed = CalendarState(operpt)
        o = fixed.seconds_from_date([2000, 1, 1, 0, 0, 0])
        feb = o + 31 * 86400
        # OPERPT shows the fixed date to both CSS2YM and CSSAFT.
        self.assertFalse(fixed.interval_due(feb, o, o, 1, "MON"))
        fixed.cperpo(False)
        self.assertTrue(fixed.interval_due(feb, o, o, 1, "MON"))
        fixed.cperpo(True)
        self.assertFalse(fixed.interval_due(feb, o, o, 1, "MON"))

    def test_calendar_date_is_immutable_and_equal_buckets_use_seconds(self):
        policy = CalendarPolicy(auto=False, gregorian=True)
        other = CalendarPolicy(auto=False, gregorian=False, ideal=False)
        when = legacy_date([2000, 1, 1, 0, 0, 0], policy)
        with self.assertRaises(AttributeError):
            when.policy = other
        with self.assertRaises(AttributeError):
            when._values = (2001, 1, 1, 0, 0, 0)
        with self.assertRaises(ValueError):
            legacy_date(when, other)
        first = legacy_date([2000, 2, 60, 0, 0, 0], policy)
        second = legacy_date([2000, 3, 31, 0, 0, 0], policy)
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        origin = legacy_date([2000, 1, 1, 0, 0, 0], policy)
        self.assertEqual(bucket(origin, first, 1, "MON"),
                         bucket(origin, second, 1, "MON"))

    def test_policy_bucket_year_and_operpt_alignment(self):
        gregorian = CalendarPolicy(auto=False, gregorian=True)
        origin = legacy_date([2000, 1, 1, 0, 0, 0], gregorian)
        end = legacy_date([2000, 12, 31, 0, 0, 0], gregorian)
        self.assertEqual(bucket(origin, end, 1, "YEAR"), 0)
        operpt = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True}})
        o_origin = legacy_date([2000, 1, 1, 0, 0, 0], operpt)
        o_end = legacy_date([2000, 2, 1, 0, 0, 0], operpt)
        self.assertEqual(bucket(o_origin, o_end, 1, "MON"), 0)
        self.assertTrue(gregorian.interval_due(86400, 86400, 0, 1, "DAY"))
        self.assertTrue(gregorian.interval_due(86400, 0, 0, 1, "DAY"))
        self.assertFalse(gregorian.interval_due(-1, -2, 0, 1, "DAY"))

    def test_interval_due_month_year_origin_and_duplicates(self):
        gregorian = CalendarPolicy(auto=False, gregorian=True)
        origin = gregorian.seconds_from_date([2000, 1, 1, 0, 0, 0])
        jan31 = gregorian.seconds_from_date([2000, 1, 31, 0, 0, 0])
        february = gregorian.seconds_from_date([2000, 2, 1, 0, 0, 0])
        july = gregorian.seconds_from_date([2000, 7, 1, 0, 0, 0])
        next_year = gregorian.seconds_from_date([2001, 1, 1, 0, 0, 0])
        dec31 = gregorian.seconds_from_date([2000, 12, 31, 0, 0, 0])
        self.assertTrue(gregorian.interval_due(february, origin, origin, 1, "MON"))
        self.assertFalse(gregorian.interval_due(jan31, origin, origin, 1, "MON"))
        self.assertTrue(gregorian.interval_due(next_year, origin, origin, 1, "YEAR"))
        self.assertFalse(gregorian.interval_due(dec31, origin, origin, 1, "YEAR"))
        self.assertTrue(gregorian.interval_due(july, origin, origin, 0.5, "MON"))
        self.assertFalse(gregorian.interval_due(
            origin + 9 * 86400, origin, origin, 0.5, "MON"))
        self.assertTrue(gregorian.interval_due(july, origin, origin, 0.5, "YEAR"))
        # OINTVL returns True for repeated time before the origin gate.
        self.assertTrue(gregorian.interval_due(
            origin, origin, origin + 1, 1, "MON"))
        self.assertFalse(gregorian.interval_due(
            origin - 1, origin - 2, origin, 1, "MON"))
        self.assertFalse(gregorian.interval_due(
            origin, origin + 1, origin, 1, "MON"))

    def test_original_operpt_calendar_examples(self):
        policy = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True}})
        start = [2000, 1, 1, 0, 0, 0]
        self.assertEqual(policy.seconds_from_date(start), 63113904000)
        self.assertEqual(policy.date_from_seconds(63113904000), (0, 3, 21, 0, 0, 0))
        self.assertEqual(policy.advance(63113904000, 1, "DAY"), 63113990400)
        self.assertEqual(policy.advance(63113904000, 1, "MON"), 9590400)
        self.assertEqual(policy.date_from_seconds(9590400, apply_perpetual=False),
                         (0, 4, 21, 0, 0, 0))
        self.assertEqual(policy.advance(63113904000, 1, "YEAR"), 38448000)
        self.assertEqual(policy.date_from_seconds(38448000, apply_perpetual=False),
                         (1, 3, 21, 0, 0, 0))
        custom = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True, "operpt": True,
                         "iyrpp": 2000, "imonpp": 2, "idaypp": 29}})
        self.assertEqual(custom.advance(63113904000, 1, "MON"), 63113904000 + 7603200)
        self.assertEqual(custom.date_from_seconds(63113904000 + 7603200,
                                                   apply_perpetual=False),
                         (2000, 3, 29, 0, 0, 0))
        self.assertEqual(custom.advance(63113904000, 1, "YEAR"), 63113904000 + 36720000)
        self.assertEqual(custom.date_from_seconds(63113904000 + 36720000,
                                                   apply_perpetual=False),
                         (2001, 3, 1, 0, 0, 0))
        gregorian = CalendarPolicy(auto=False, gregorian=True)
        self.assertEqual(gregorian.integration_seconds(
            [2000, 1, 31, 6, 0, 0], duration=1, duration_unit="MON"), 2678400)
        self.assertEqual(gregorian.integration_seconds(
            [2000, 2, 29, 0, 0, 0], duration=1, duration_unit="YEAR"), 366 * 86400)
        clock = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True,
                         "isecmn": 10, "iminhr": 10, "ihrday": 10}})
        self.assertEqual(clock.seconds_from_date([2000, 1, 1, 0, 0, 0]), 730485000)
        self.assertEqual(clock.integration_seconds(
            [2000, 1, 1, 0, 0, 0], duration=1, duration_unit="DAY"), 1000)
