import os

from vera.brain.worker import _largest_partial, download_progress


def test_download_progress_names_the_fraction():
    text = download_progress(2_100_000_000, 5_000_000_000)
    assert text == "thinking  Downloading the model, 42%, 2.1 GB of 5.0 GB"


def test_download_progress_waits_until_the_size_is_known():
    assert download_progress(0, 0) is None


def test_download_progress_can_include_the_speed():
    text = download_progress(2_100_000_000, 5_000_000_000, rate=4_200_000)
    assert text == "thinking  Downloading the model, 42%, 2.1 GB of 5.0 GB, 4 MB/s"


def test_an_interrupted_download_is_the_one_that_resumes(tmp_path):
    etag = "abc123"
    small = tmp_path / f"{etag}.11111111.incomplete"
    large = tmp_path / f"{etag}.22222222.incomplete"
    other = tmp_path / "different.33333333.incomplete"
    small.write_bytes(b"small")
    large.write_bytes(b"this one is the longest partial")
    other.write_bytes(b"leave me")

    chosen = _largest_partial(str(tmp_path), etag)

    assert chosen == str(tmp_path / f"{etag}.partial")
    assert os.path.getsize(chosen) == len(b"this one is the longest partial")
    assert not small.exists()
    assert not large.exists()
    assert other.exists()
