import pytest
from fastapi import HTTPException

from api import FermentationPhase, _phases_to_dataframe, _run_simulation


def phase(**overrides):
    values = {
        "Phase": 1,
        "Q_Air": 10,
        "Bolus_C": 1,
        "Feed_C": 0.05,
        "Bolus_N": 0.5,
        "Feed_N": 0.025,
        "Drehzahl": 800,
        "Druck": 0.01,
        "Dauer": 0.1,
        "V_Start": 25,
        "T": 30,
        "pH": 7,
        "DO": 100,
        "c_x0": 0.5,
        "c_C_Source": 250,
        "c_N_Source": 250,
        "Q_Out": 1,
        "Model": "1",
    }
    return FermentationPhase(**{**values, **overrides})


def test_new_inputs_reach_the_dataframe():
    df = _phases_to_dataframe([phase()])

    assert df.loc[0, "V_Start"] == 25
    assert df.loc[0, "c_C_Source"] == 250
    assert df.loc[0, "c_N_Source"] == 250
    assert df.loc[0, "Feed_N"] == 0.025
    assert df.loc[0, "Q_Out"] == 1


def test_old_v_l_alias_still_works():
    df = _phases_to_dataframe([phase(V_Start=None, V_L=25)])

    assert df.loc[0, "V_Start"] == 25


def test_null_optional_inputs_default_to_zero():
    df = _phases_to_dataframe([phase(Feed_N=None, Q_Out=None)])

    assert df.loc[0, "Feed_N"] == 0
    assert df.loc[0, "Q_Out"] == 0


def test_missing_start_volume_is_rejected():
    with pytest.raises(HTTPException) as error:
        _run_simulation([phase(V_Start=None)])

    assert error.value.status_code == 422


def test_simulation_accepts_the_new_inputs():
    result = _run_simulation([phase()])

    assert not result.empty


def test_derived_columns_keep_their_inputs():
    result = _run_simulation(
        [phase(Q_Air=10, Drehzahl=800, Druck=0.01)],
    )

    assert result["V_L"].iloc[0] == pytest.approx(25)
    assert result["Begasungsrate"].iloc[0] == pytest.approx(10)
    assert result["Drehzahl"].iloc[0] == pytest.approx(800)
    assert result["Druck"].iloc[0] == pytest.approx(0.01)
    assert result["c_DO_proz"].iloc[0] == pytest.approx(100)


def test_sampling_matches_the_authoritative_remote():
    result = _run_simulation([phase(Dauer=10)])

    assert len(result) == 150
