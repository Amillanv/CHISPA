"""Tests of the fires of a year with no annual map: the time of a known outcome and the months
of the Monitor map."""

import json
from datetime import UTC, date, datetime

import numpy as np
import pytest

from chispa.evaluation import monitor_fires
from chispa.evaluation.monitor_fires import known_until, month_of_test
from chispa.sources import burnday, monitor

NOW = datetime(2024, 8, 20, tzinfo=UTC)


def test_outcome_is_known_the_delay_after_the_moment_of_an_alert(monkeypatch):
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_DELAY_DAYS", 60)
    # The map has the months to October: it ends at the start of 1 November.
    # 60 days before that is the start of 2 September.
    assert known_until(2026, 10) == datetime(2026, 9, 2, tzinfo=UTC)
    # A map to December ends at the start of the next year.
    assert known_until(2025, 12) == datetime(2025, 11, 2, tzinfo=UTC)


def test_test_reads_the_map_of_the_month_that_gave_its_last_alert(monkeypatch):
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_DELAY_DAYS", 60)
    # The last moment of a test alert is 2 September: 60 days later October ends.
    monkeypatch.setattr("chispa.config.RISK_TEST_UNTIL", datetime(2026, 9, 2, tzinfo=UTC))
    assert month_of_test() == 10
    assert known_until(2026, month_of_test()) == datetime(2026, 9, 2, tzinfo=UTC)
    monkeypatch.setattr("chispa.config.RISK_TEST_UNTIL", datetime(2026, 11, 2, tzinfo=UTC))
    assert month_of_test() == 12


def published(raw_dir, year: int, months: dict[int, str]) -> None:
    folder = raw_dir / "monitor" / f"{year}-{max(months):02d}"
    folder.mkdir(parents=True)
    (folder / "published.json").write_text(json.dumps(months))


def test_map_of_now_has_the_months_that_came_before_now(tmp_path, monkeypatch):
    monkeypatch.setattr("chispa.config.RISK_LIVE_DAYS", 30)
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_WINDOW_DAYS", 365)
    published(tmp_path, 2023, {11: "2023-12-12T00:00:00+00:00", 12: "2024-01-14T00:00:00+00:00"})
    published(tmp_path, 2024, {6: "2024-07-11T00:00:00+00:00", 7: "2024-08-25T00:00:00+00:00"})
    # On 20 August the map of July was not there: it came on 25 August.
    assert monitor_fires.map_months(NOW, tmp_path) == {2023: 12, 2024: 6}
    assert monitor.months_on_disk(2024, tmp_path) == 7
    assert monitor.months_on_disk(2022, tmp_path) == 0
    # A download of August that stopped has a folder with no file `published.json`: it is not
    # a map, and the next look for a new month gets it again.
    (tmp_path / "monitor" / "2024-08").mkdir()
    assert monitor.months_on_disk(2024, tmp_path) == 7
    # On 5 January 2025 the new year has no month in the map. An answer of that day can be for
    # a moment of December, and its window of 365 days starts in 2023: three years.
    assert list(monitor_fires.outcome_years(datetime(2025, 1, 5, tzinfo=UTC))) == [2023, 2024, 2025]
    assert monitor_fires.map_months(datetime(2025, 1, 5, tzinfo=UTC), tmp_path) == {
        2023: 12,
        2024: 7,
    }
    assert list(monitor_fires.outcome_years(NOW)) == [2023, 2024]


def test_month_of_burn_days_can_be_absent_only_while_the_product_is_late(tmp_path, monkeypatch):
    monkeypatch.setattr("chispa.config.BURNDAY_LATE_DAYS", 60)
    for year, months in ((2026, 10), (2025, 10)):
        folder = tmp_path / "burnday" / str(year)
        folder.mkdir(parents=True)
        for month in range(1, months + 1):
            np.savez_compressed(folder / f"{month:02d}.npz", day=np.ones((2, 2), dtype=np.uint16))
    # On 20 January 2027, November 2026 ended 51 days before: the product can be without it.
    monkeypatch.setattr(burnday, "_today", lambda: date(2027, 1, 20))
    found = burnday.read_year(2026, tmp_path)
    assert found.shape == (12, 2, 2) and found[9].all() and not found[10].any()
    # 2025 with no file for November is a download that stopped: its end was long before.
    with pytest.raises(RuntimeError, match="fetch burnday --year 2025"):
        burnday.read_year(2025, tmp_path)
    # On 1 March 2027, November 2026 ended 91 days before: its file must be there.
    monkeypatch.setattr(burnday, "_today", lambda: date(2027, 3, 1))
    with pytest.raises(RuntimeError, match="fetch burnday --year 2026"):
        burnday.read_year(2026, tmp_path)
    # A new year with no file: on 20 February the product is without January, and no month has
    # a burn day.
    monkeypatch.setattr(burnday, "_today", lambda: date(2027, 2, 20))
    assert not burnday.read_year(2027, tmp_path).any()
