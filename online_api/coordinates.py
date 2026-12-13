"""Single XYZ conformers shared by the anonymous API and geometry worker."""
import math
import re
from collections import Counter
from decimal import Decimal


_SYMBOLS = frozenset((
    'H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn '
    'Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd '
    'Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf '
    'Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts'
).split())  # Atomic number must be below the model embedding size (118).
_NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')


def canonical_xyz(value):
    """Strip the comment, retaining atom order and full numeric precision in Å."""
    if not isinstance(value, str) or len(value) > 32768:
        raise ValueError('Supply one XYZ conformer with 2–80 atoms')
    lines = value.lstrip('\ufeff').strip().splitlines()
    if not lines or not re.fullmatch(r'[0-9]{1,4}', lines[0].strip()):
        raise ValueError('XYZ requires an atom count and a comment line')
    size = int(lines[0])
    if not 2 <= size <= 80 or len(lines) != size + 2:
        raise ValueError('XYZ must contain exactly the declared 2–80 atoms in a single conformer')
    rows = [str(size), 'MindSpec XYZ']
    coords = []
    for number, row in enumerate(lines[2:], 3):
        fields = row.replace('−', '-').split()
        if (len(fields) != 4 or fields[0].capitalize() not in _SYMBOLS
                or not all(_NUMBER.fullmatch(v) for v in fields[1:])):
            raise ValueError(f'XYZ line {number} requires an element and three coordinates in Å')
        xyz = tuple(float(x) for x in fields[1:])
        if not all(math.isfinite(x) and abs(x) <= 10000 for x in xyz):
            raise ValueError(f'Invalid XYZ coordinates on line {number}')
        if any(math.dist(xyz, other) < 0.3 for other in coords):
            raise ValueError(f'XYZ line {number} is within 0.3 Å of another atom. Check the units.')
        coords.append(xyz)
        # RDKit's XYZ reader rejects exponential notation, including e-07.
        rows.append(' '.join([fields[0].capitalize(), *(format(Decimal(str(v)), 'f') for v in xyz)]))
    if not any(math.dist(a, b) < 5 for i, a in enumerate(coords) for b in coords[:i]):
        raise ValueError('XYZ contains no neighbours within the 5 Å cutoff')
    return '\n'.join(rows) + '\n'


def xyz_summary(xyz):
    counts = Counter(row.split()[0] for row in xyz.splitlines()[2:])
    priority = {'C':0, 'H':1} if 'C' in counts else {}
    symbols = sorted(counts, key=lambda el: (priority.get(el, 2), el))
    formula = ''.join(el + (str(counts[el]) if counts[el] > 1 else '') for el in symbols)
    return {'atom_count':sum(counts.values()), 'formula':formula, 'unit':'Å'}
