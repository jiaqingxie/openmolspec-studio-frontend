import assert from "node:assert/strict";
import { test } from "node:test";
import {
  parseSpectrumFile,
  parseXyzMolecule,
  resolveMoleculeNameOrSmiles,
  summarizeAttachmentsForPrompt,
} from "../lib/chemistry-client.ts";
import { formatToolName, groupMindSpecTools } from "../lib/science.ts";

test("resolves Chinese and English common molecule names into canonical SMILES", () => {
  assert.equal(resolveMoleculeNameOrSmiles("阿司匹林"), "CC(=O)Oc1ccccc1C(=O)O");
  assert.equal(resolveMoleculeNameOrSmiles("ethanol"), "CCO");
  assert.equal(resolveMoleculeNameOrSmiles("CCCC#N"), "CCCC#N");
});

test("parses uploaded XYZ molecule and 2-column IR / NMR spectra cleanly", () => {
  const xyz = `3\nwater\nO 0.0 0.0 0.0\nH 0.757 0.586 0.0\nH -0.757 0.586 0.0`;
  const mol = parseXyzMolecule(xyz, "water.xyz");
  assert.equal(mol.formula, "H2O");
  assert.equal(mol.atom_count, 3);

  const nmr = parseSpectrumFile("1.24\n3.68\n4.82", "ethanol_1h.txt", "nmr_1h");
  assert.deepEqual(nmr.wavenumber, [1.24, 3.68, 4.82]);
  assert.equal(nmr.axis_unit, "ppm");

  const summary = summarizeAttachmentsForPrompt([
    {
      id: "att1",
      name: "ethanol_1h.txt",
      kind: "spectrum",
      modality: "nmr_1h",
      size: 16,
      spectrum: nmr,
    },
  ]);
  assert.match(summary, /1H NMR/);
  assert.match(summary, /1\.24/);
});

test("tool grouping hides unpublished entries and formats MindSpec tool names", () => {
  const groups = groupMindSpecTools([
    "nmr.forward.1H",
    "nmr.hsqc.transpeaknet",
    "ms.forward.glacier",
    "ms.annotation.mechfrag",
    "nmr.verify.closed_loop",
    "spectra_verify_closed_loop",
  ]);
  const allIds = groups.flatMap((g) => g.items.map((i) => i.id));
  assert.deepEqual(allIds, ["nmr.forward.1H", "nmr.hsqc.transpeaknet", "ms.forward.glacier"]);
  assert.equal(formatToolName("nmr.forward.1H"), "预测 ¹H 氢谱与质子积分");
});
