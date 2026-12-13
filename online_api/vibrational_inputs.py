"""Input contracts shared by the API and the isolated gap worker."""

CHANNELS = frozenset({'ir', 'raman', 'nmr_h', 'nmr_c'})


def spectral_channels(task):
    if task.endswith(('.hc', '_hc')):
        return CHANNELS
    if task == 'vibrational.ir.nist_calibrate':
        return {'ir'}
    if task.endswith(('.ir', '.raman')):
        return {task.rsplit('.', 1)[1]}
    return {'ir', 'raman'}


def check_spectra(task, inputs, *, require_all):
    """Only absent channels can be generated. Never replace malformed measurements."""
    if inputs.get('reference_profile', 'openspec') != 'openspec':
        raise ValueError(f'{task} requires the 1024-point openSpec grid. QM9S uses 997 points.')
    expected = spectral_channels(task)
    missing = expected.difference(inputs)
    if missing == expected and CHANNELS.intersection(inputs):
        raise ValueError(f'{task} requires {", ".join(sorted(expected))}. The supplied channels do not match.')
    for channel in sorted(expected.intersection(inputs)):
        values = inputs[channel]
        grid = channel in ('ir', 'raman')
        # Both gap checkpoints consume float32. Reject overflow, bools and nested arrays
        # before NumPy can flatten or coerce them into a superficially valid grid.
        limit = 3.4028234663852886e38 if grid else 10000
        if (not isinstance(values, list) or not values
                or (len(values) != 1024 if grid else len(values) > 256)
                or any(type(v) not in (int, float) or not -limit <= v <= limit for v in values)):
            description = '1024 finite values on the openSpec grid' if grid else '1–256 finite ppm shifts'
            raise ValueError(f'{channel} requires {description}')
    if require_all and missing:
        raise ValueError(f'{task} is missing required channels: {", ".join(sorted(missing))}')
    return missing
