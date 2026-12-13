// Exact binary Tanimoto search over the training spectra for batch evaluation.
// The scan order breaks equal-similarity ties by the training record index.
#include <cstdint>
#include <array>
#include <cstring>

extern "C" void top8(const uint64_t* library, const int *sizes, int rows,
                     const uint64_t* query, int count, int* indices, double* sims) {
    for (int i = 0; i < count; i++) {
        int nq = 0;
        for (int b = 0; b < 8; b++) nq += __builtin_popcountll(query[i * 8 + b]);
        double* score = sims + 8*i;
        int* index = indices + 8*i;
        for (int j = 0; j < 8; j++) score[j] = -1.;
        for (int j = 0; j < rows; j++) {
            int intersection = 0;
            for (int b = 0; b < 8; b++)
                intersection += __builtin_popcountll(library[8*j+b] & query[i*8+b]);
            const int total = sizes[j] + nq - intersection;
            if (intersection < score[7] * total) continue;
            const double value = total ? double(intersection)/total : 1.;
            if (value <= score[7]) continue;
            int p = 7;
            for (; p > 0 && score[p-1] < value; p--) {
                score[p] = score[p-1];
                index[p] = index[p-1];
            }
            score[p] = value;
            index[p] = j;
        }
    }
}
