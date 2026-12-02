"""Pelatihan terjadwal model NO2: ekstensi dataset, snapshot, LOSO, gerbang kualitas, registrasi alias ``candidate``.

Paket ini tidak pernah memindahkan alias ``production``; promosi adalah keputusan tim (job ``model-register``).
Impor ringan: ``run_training_job`` dimuat saat dipakai agar ``python -m spatial_model.pipeline config|gates`` tidak
menarik dependensi pelatihan.
"""


def run_training_job(*args, **kwargs):
    from .run import run_training_job as _run

    return _run(*args, **kwargs)


__all__ = ["run_training_job"]
