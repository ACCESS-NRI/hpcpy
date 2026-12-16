import json
from datetime import datetime, timedelta

import pytest

import hpcpy.constants as hc
import hpcpy.exceptions as hx
import hpcpy.utilities as hu
from hpcpy import PBSClient
from hpcpy.job import Job


@pytest.fixture
def client():
    return PBSClient()


@pytest.fixture
def status_json():
    return open(
        hu.get_installed_root() / "data" / "test" / "status-pbs.json", "rb"
    ).read()


@pytest.fixture
def job_id():
    return "132058409.gadi-pbs"


@pytest.fixture
def job():
    _job = Job("132058409.gadi-pbs", PBSClient(), auto_update=False)
    _job._auto_update = True
    return _job


def _change_status(status_json, job_id, new_status):
    """Helper function to adjust statuses at runtime without having multiple test references.

    Parameters
    ----------
    status_json : bytes
        Bytes from loading the status json.
    new_status : str
        A new status to inject.

    Returns
    -------
    bytes
        Modified status_json with new status.
    """

    # Decode the byte array
    status_json = json.loads(status_json.decode("utf-8"))

    # Override the status
    status_json["Jobs"][job_id]["job_state"] = new_status

    # Re-encode and pass to the caller
    return json.dumps(status_json).encode()


def test_directives(client):
    """Test if the directives are properly interpolated"""
    expected = "qsub -q express -l walltime=10:00:00 test.sh"
    result = client.submit(
        "test.sh", directives=["-q express", "-l walltime=10:00:00"], dry_run=True
    )

    assert result == expected


def test_depends_on(client):
    """Test if the depends_on argument is correctly applied."""
    expected = "qsub -W depend=afterok:job1:job2 test.sh"
    result = client.submit("test.sh", depends_on=["job1", "job2"], dry_run=True)

    assert result == expected


def test_depends_on_normalise(client):
    """Test if the depends_on argument is correctly applied with a mix of strs and objects."""
    expected = "qsub -W depend=afterok:job1:job2 test.sh"
    job2 = Job("job2", auto_update=False, client=client)
    result = client.submit("test.sh", depends_on=["job1", job2], dry_run=True)

    assert result == expected


def test_depends_on_explicit_state(client):
    """Test if a single (state, job) tuple is correctly applied."""
    expected = "qsub -W depend=afternotok:job1 test.sh"
    result = client.submit("test.sh", depends_on=[("afternotok", "job1")], dry_run=True)

    assert result == expected


def test_depends_on_mixed_states(client):
    """Test a mix of bare jobs (assumed afterok) and explicit-state tuples."""
    expected = "qsub -W depend=afterok:job1,afternotok:job2 test.sh"
    job2 = Job("job2", auto_update=False, client=client)
    result = client.submit(
        "test.sh", depends_on=["job1", ("afternotok", job2)], dry_run=True
    )

    assert result == expected


def test_depends_on_grouped_same_state(client):
    """Test that multiple jobs sharing the same explicit state are grouped together."""
    expected = "qsub -W depend=afterany:job1:job2,afterok:job3 test.sh"
    result = client.submit(
        "test.sh",
        depends_on=[("afterany", "job1"), ("afterany", "job2"), "job3"],
        dry_run=True,
    )

    assert result == expected


def test_depends_on_before_state(client):
    """Test a PBS-specific 'before' family state, which SLURM does not support."""
    expected = "qsub -W depend=beforeok:job1 test.sh"
    result = client.submit("test.sh", depends_on=[("beforeok", "job1")], dry_run=True)

    assert result == expected


def test_depends_on_unsupported_state(client):
    """Test that an unknown dependency state raises a ValueError."""
    with pytest.raises(ValueError):
        client.submit("test.sh", depends_on=[("bogus", "job1")], dry_run=True)


def test_depends_on_invalid_tuple(client):
    """Test that a tuple not of length 2 raises a TypeError."""
    with pytest.raises(TypeError):
        client.submit(
            "test.sh", depends_on=[("afterok", "job1", "extra")], dry_run=True
        )


def test_delay(client):
    """Test if delay is correctly applied"""
    run_at = datetime(2200, 7, 26, 12, 0, 0)
    run_at_str = run_at.strftime("%Y%m%d%H%M.%S")
    expected = f"qsub -a {run_at_str} test.sh"
    result = client.submit("test.sh", delay=run_at, dry_run=True)

    assert result == expected


def test_queue(client):
    """Test if the queue argument is added."""
    expected = "qsub -q express test.sh"
    result = client.submit("test.sh", dry_run=True, queue="express")

    assert result == expected


def test_walltime(client):
    """Test if the walltime argument is added."""
    expected = "qsub -l walltime=2:30:12 test.sh"
    result = client.submit(
        "test.sh", dry_run=True, walltime=timedelta(hours=2, minutes=30, seconds=12)
    )

    assert result == expected


def test_storage(client):
    """Test if the storage argument is added."""
    expected = "qsub -l storage=gdata/rp23+scratch/rp23 test.sh"
    result = client.submit(
        "test.sh", dry_run=True, storage=["gdata/rp23", "scratch/rp23"]
    )

    assert result == expected


def test_variables(client):
    """Test passing variables to the qsub command."""
    expected = "qsub -v var1=1234,var2=abcd test.sh"
    result = client.submit(
        "test.sh", dry_run=True, variables={"var1": 1234, "var2": "abcd"}
    )

    assert result == expected


def test_variables_spaces(client):
    """Test the error reported in https://github.com/ACCESS-NRI/hpcpy/issues/52"""
    expected = "qsub -v \"msg='HELLO WORLD'\" job.sh"

    result = client.submit("job.sh", dry_run=True, variables={"msg": "HELLO WORLD"})

    assert result == expected


def test_variables_empty(client):
    """Test passing empty variables dict to the qsub command works as expected."""
    expected = "qsub test.sh"
    result1 = client.submit("test.sh", dry_run=True, variables={})
    result2 = client.submit("test.sh", dry_run=True)

    assert result1 == expected
    assert result2 == expected


def test_submit(fp, client, status_json, job_id):
    """Test if the submit command is executed."""
    job_script = "test.sh"

    # Register the qsub command
    fp.register(f"qsub {job_script}".split(), stdout=job_id)

    # Register the qstat command
    fp.register(f"qstat -x -f -F json {job_id}".split(), stdout=status_json)

    # Submit the job, should return a job object
    job = client.submit(job_script)

    # Assert that the job object is correct
    assert isinstance(job, Job)

    # Assert that the job ID is correct
    assert job_id == job.id


def test_status(fp, client, status_json, job_id):
    """Test if the status command is executed as expected."""

    # Register the qstat command
    fp.register(f"qstat -x -f -F json {job_id}".split(), stdout=status_json)

    # Get the generic status of the job
    status = client.status(job_id)[0]
    assert status == hc.STATUS_QUEUED


def test_status_job_not_found(fp, client, job_id):
    """Test that an unknown job ID raises JobNotFoundException."""

    # Register the qstat command to fail as PBS does for an unknown/expired job
    fp.register(
        f"qstat -x -f -F json {job_id}".split(),
        returncode=153,
        stderr=f"qstat: Unknown Job Id {job_id}\n",
    )

    with pytest.raises(hx.JobNotFoundException):
        client.status(job_id)


def test_status_other_shell_exception(fp, client, job_id):
    """Test that an unrelated shell failure still raises ShellException."""

    # Register the qstat command to fail for an unrelated reason
    fp.register(
        f"qstat -x -f -F json {job_id}".split(),
        returncode=1,
        stderr="qstat: Permission denied\n",
    )

    with pytest.raises(hx.ShellException):
        client.status(job_id)


def test_hold_release(fp, client, status_json, job_id):
    """Test client.hold()"""

    # Register the qstat command
    fp.register(f"qstat -x -f -F json {job_id}".split(), stdout=status_json)

    job = Job(job_id, client)
    assert job.status != hc.STATUS_HELD

    # Register the hold command
    fp.register(f"qhold {job_id}".split(), stdout=None)

    # Register the qstat command with an updated status
    fp.register(
        f"qstat -x -f -F json {job_id}".split(),
        stdout=_change_status(status_json, job_id, "H"),
    )

    job.hold()  # Will update the status in the background

    assert job._status == hc.STATUS_HELD

    # Register the qstat command with an updated status
    fp.register(
        f"qstat -x -f -F json {job_id}".split(),
        stdout=_change_status(status_json, job_id, "Q"),
    )

    # Register the hold command
    fp.register(f"qrls {job_id}".split(), stdout=None)

    # Release the job, also updates status in the background
    job.release()

    # Ensure it is queued
    assert job._status == hc.STATUS_QUEUED


@pytest.mark.parametrize(
    "do_purge, module_use, modules, pops",
    [
        # Purge, no use
        (True, None, "module1", [1, 2, 4]),
        # No purge, no use
        (False, None, "module1", [0, 1, 2, 4]),
        # Purge, use
        (True, "/path/to/modules1", "module1", [2, 4]),
        # No purge, use
        (False, "/path/to/modules1", "module1", [0, 2, 4]),
        # Multiple use
        (True, ["/path/to/modules1", "/path/to/modules2"], "module1", [4]),
        # Multiple modules, multiple paths
        (True, ["/path/to/modules1", "/path/to/modules2"], ["module1", "module2"], []),
        # Nothing
        (False, None, None, [0, 1, 2, 3, 4]),
    ],
)
def test_modules_head(client, do_purge, module_use, modules, pops):
    """Test {{ modules_head }} generation."""

    # Generate the block
    result = client._generate_modules_head(do_purge, module_use, modules)

    # We start from the full example, then remove what we don't need
    full_example = [
        "module purge",
        "module use /path/to/modules1",
        "module use /path/to/modules2",
        "module load module1",
        "module load module2",
    ]

    # Copy full example
    expected = full_example

    # Reverse the indices so they are all still valid as things are popped.
    for pop in sorted(pops, reverse=True):
        expected.pop(pop)

    assert result == "\n".join(expected)


def test_command_history(fp, client, job_id):
    """Test if the submit command is executed."""
    job_script = "test.sh"

    # Register the qsub command
    fp.register(f"qsub {job_script}".split(), stdout=job_id)

    job = client.submit(job_script)

    # Test that the history comes out of the client
    assert client.history[-1] == "qsub test.sh"

    # And also the job
    assert job.history == client.history
