"""Check complete scopes against the real archived evidence, without changing it."""
import os
from pathlib import Path
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis_engine import call_scores, metrics, scored_windows, session_data
from research import Archive, import_zip, load_model


@pytest.fixture(scope='module')
def scored(tmp_path_factory):
    source = os.getenv('V2_LATEST_EVIDENCE')
    if not source:
        pytest.skip('Set V2_LATEST_EVIDENCE to the 16/11 evidence ZIP.')
    database = tmp_path_factory.mktemp('full_analysis') / 'archive.db'
    archive = Archive(database)
    archive.seed()
    import_zip(source, database)
    return scored_windows(archive.calls(), {v: load_model(v) for v in ('v1', 'v2')})


def test_full_archive_denominator_and_call_weighting(scored):
    v1, v2 = metrics(scored, 'KNN_V1'), metrics(scored)
    assert (v2['calls'], v2['windows'], v2['excluded'], v2['correct']) == (152, 3338, 2, 3313)
    assert v1['correct'] == 3210
    table = call_scores(scored)
    assert table.scored.sum() == 3338
    assert table.KNN_V2_correct.sum() / table.scored.sum() == v2['accuracy']
    assert scored[scored.train_v2].run_id.nunique() == 42


def test_s04_all_twelve_and_s05(scored):
    s04 = metrics(session_data(scored, 'V2-S04'))
    assert (s04['calls'], s04['windows'], s04['correct']) == (12, 265, 260)
    assert s04['matrix'] == [[113, 1, 0], [1, 57, 2], [0, 1, 90]]
    s05 = metrics(session_data(scored, 'V2-S05'))
    assert (s05['calls'], s05['windows'], s05['correct']) == (12, 264, 263)


def test_multiple_selected_attempts_are_not_silently_combined(scored):
    import pandas as pd
    data = session_data(scored, 'V2-S04')
    duplicate = data.iloc[:1].copy()
    duplicate['run_id'] = 'OTHER_RUN_SAME_SLOT'
    with pytest.raises(ValueError):
        session_data(pd.concat([data, duplicate]), 'V2-S04')
