import { test } from "node:test";
import assert from "node:assert/strict";
import { saveMoleculeLocally } from "../lib/api.ts";
import { loadAttachment } from "../lib/attachments.ts";
import type { Attachment, Molecule } from "../lib/types.ts";

const saved: Molecule = {
  id: "saved-water-conformer",
  smiles: "O",
  formula: "H2O",
  molecular_weight: 18.015,
  atom_count: 3,
  inchi_key: "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
  molblock: "uploaded-coordinate-input",
  xyz: "3\nuploaded water\nO 10.0 20.0 30.0\nH 10.0 20.0 31.0\nH 10.0 21.0 30.0\n",
  svg: '<svg xmlns="http://www.w3.org/2000/svg"/>',
};

const attachment: Attachment = {
  id: "upload-xyz",
  name: "water.xyz",
  kind: "molecule",
  molecule_id: saved.id,
  smiles: "O",
  size: 90,
};

test("new and historical XYZ attachments load the exact stored coordinates without regenerating geometry", async () => {
  saveMoleculeLocally(saved);
  for (const input of [
    attachment,
    JSON.parse(JSON.stringify(attachment)) as Attachment,
  ]) {
    const loaded = await loadAttachment(input);
    assert.equal(loaded.kind, "molecule");
    if (loaded.kind === "molecule") {
      assert.equal(loaded.molecule.id, saved.id);
      assert.equal(loaded.molecule.xyz, saved.xyz);
      assert.equal(loaded.molecule.molblock, saved.molblock);
    }
  }
  await assert.rejects(
    loadAttachment({ ...attachment, molecule_id: undefined }),
    /保存.*结构/,
  );
});
