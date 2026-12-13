"""Refine HMBC coordinates while preserving the existing connectivity rule."""


def coordinates(smiles, model):
    return {
        nuc: {
            i: site["shift_ppm"]
            for site in model.predict(smiles, nuc)
            for i in site["atom_indices"]
        }
        for nuc in ("1H", "13C")
    }


def revise(base, atom, weight):
    peaks = []
    for peak in base["peaks"]:
        h = atom["1H"][peak["h_atom_idx"]]
        c = atom["13C"][peak["c_atom_idx"]]
        peaks.append(
            dict(
                peak,
                h_ppm=round((1 - weight) * peak["h_ppm"] + weight * h, 2),
                c_ppm=round((1 - weight) * peak["c_ppm"] + weight * c, 1),
            )
        )
    return dict(
        base,
        peaks=peaks,
        model="MindSpec HMBC · graph ensemble",
        benchmark_note="Predicted coordinates of candidate 2- and 3-bond correlations. Experimental visibility depends on coupling.",
    )
