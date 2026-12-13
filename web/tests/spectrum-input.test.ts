import assert from "node:assert/strict";
import { test } from "node:test";
import {parseSpectrumFile, spectrumInputs, parseXyzMolecule, xyzInput, summarizeAttachmentsForPrompt} from "../lib/chemistry-client.ts";
import type {Spectrum, Attachment, SpectrumMetadata} from "../lib/types.ts";

const metadata: SpectrumMetadata = {
  axis_unit:"cm^-1", domain:"experimental", intensity_unit:"a.u.", axis_mode:"explicit",
};

function attachment(spectrum: Spectrum): Attachment {
  return {id:"sample", name:spectrum.name, kind:"spectrum", size:1, spectrum};
}

test("preserve all labelled NMR peaks, including Unicode minus and scientific notation", () => {
  const file = "预测拉曼和碳谱.csv";
  const h = parseSpectrumFile('\uFEFF"ppm","intensity"\r\n"−.523456","3"\r\n1.12487e+0，2',file,"nmr_1h");
  const shifts = Array.from({length:256},(_,i)=>i+0.123456);
  const c = parseSpectrumFile("# comment\n"+shifts.join("\n"),"c.txt","nmr_13c");
  assert.deepEqual(h.intensity,[3,2]);
  assert.equal(c.axis_mode,"explicit");
  assert.deepEqual(spectrumInputs([attachment(h),attachment(c)]), {
    nmr_h:{domain:"experimental",values:[-0.523456,1.12487]},
    nmr_c:{domain:"experimental",values:shifts},
  });
  assert.throws(()=>spectrumInputs([attachment(h),attachment(h)]),/分开发送/);
  assert.throws(()=>parseSpectrumFile(shifts.concat(7).join("\n"),file,"nmr_13c"),/256/);
});

test("HSQC submission retains every [carbon, proton] pair, with display axes transposed", () => {
  const pairs = Array.from({length:70},(_,i)=>[14.45678+i,0.456789+i/10]);
  const file = "13C,1H\n" + pairs.map(p=>p.join(",")).join("\n");
  const s = parseSpectrumFile(file,"test","hsqc");
  assert.deepEqual(s.wavenumber,pairs.map(p=>p[1]));
  assert.deepEqual(s.intensity,pairs.map(p=>p[0]));
  assert.deepEqual(spectrumInputs([attachment(s)])?.hsqc_peaks?.values,pairs);
  assert.throws(()=>parseSpectrumFile("1H,13C\n1,18","test","hsqc"),/顺序/);
  assert.throws(()=>parseSpectrumFile("18","test","hsqc"),/第 1 行/);
  assert.throws(()=>parseSpectrumFile("13C ppm\n18","test","nmr_1h"),/核种/);
  assert.throws(()=>parseSpectrumFile("Wavenumber,%T\n400,1\n4000,80","test","ir"),/%T/);
});

for (const bad of ["3.6", "3.6,", ",2", "NaN,2", "0x11,2", "3.6,1e999", "3.6,2,4", "oops", "2,,3", "1.2\t", "\t3.6"]) {
  test("reject malformed data on the original line " + JSON.stringify(bad), () => {
    assert.throws(()=>parseSpectrumFile("ppm,intensity\n1.2,3\n\n"+bad,"f","nmr_1h"),/第 4 行/);
  });
}

test("vibrational spectra preserve the preview and use ascending normalized model inputs", () => {
  const sp = parseSpectrumFile("4000,100\n2200,10\n400,100","ir","ir",{...metadata,intensity_unit:"%T"});
  const ramp = Array.from({length:1024},(_,i)=>i);
  const r = parseSpectrumFile(ramp.join("\n"),"raman","raman",{...metadata,axis_mode:"model_grid",domain:"theoretical"});
  const inputs = spectrumInputs([attachment(sp),attachment(r)]);
  assert.equal(inputs?.raman?.domain,"theoretical");
  assert.deepEqual(inputs?.raman?.values,ramp.map(i=>i/1023));
  assert.deepEqual(sp.wavenumber,[4000,2200,400]);
  assert.deepEqual(sp.intensity,[100,10,100]);
  const grid = inputs?.ir?.values;
  assert.equal(grid?.length,1024);
  assert.equal(grid?.[0],0);
  assert.equal(grid?.[1023],0);
  assert.ok(Math.abs(Number(grid?.[511])-1)<1e-12);
});

test("invalid grids, duplicate samples, incomplete ranges and unknown units do not reach inference", () => {
  assert.throws(()=>parseSpectrumFile("1\n2","f","ir",metadata),/横轴格式/);
  assert.throws(()=>parseSpectrumFile("1\n2","f","raman",{...metadata,axis_mode:"model_grid"}),/1024/);
  for (const sp of [
    parseSpectrumFile("400,1\n400,2\n4000,3","f","ir"),
    parseSpectrumFile("400,1\n4000,1","f","ir"),
    parseSpectrumFile("500,1\n3000,2","f","ir"),
    parseSpectrumFile("400,1\n4000,2","f","raman",{...metadata,axis_unit:"nm"}),
  ]) {
    assert.equal(sp.quality?.model_eligible,false);
    assert.throws(()=>spectrumInputs([attachment(sp)]));
  }
});

test("a long spectrum does not overflow the argument stack", () => {
  const s=parseSpectrumFile(Array.from({length:140000},(_,i)=>[i/10,i].join(",")).join("\n"),"large","ir");
  assert.equal(spectrumInputs([attachment(s)])?.ir?.values.length,1024);
});

function structure(text: string): Attachment {
  const molecule = parseXyzMolecule(text, "ethanol.xyz");
  return {id:"xyz", name:"ethanol.xyz", kind:"molecule", size:text.length, molecule};
}

test("XYZ keeps every atom without treating a filename, comment or coordinates as chat content", () => {
  const lines = Array.from({length:60}, (_,i) => "C " + i + " 0.757123456 −1.23e-7");
  const file = structure(["60","predict ethanol, assign",...lines].join("\r\n"));
  const xyz = xyzInput([file])!;
  assert.equal(xyz.split("\n").length,62);
  assert.ok(xyz.endsWith("C 59 0.757123456 -1.23e-7"));
  assert.doesNotMatch(xyz, /ethanol|assign/);
  assert.equal(file.molecule?.formula,"C60");
  assert.equal(summarizeAttachmentsForPrompt([file]),"");
  assert.equal(spectrumInputs([file]),undefined);
  assert.throws(()=>xyzInput([file,file]),/分开发送/);
  assert.throws(()=>xyzInput([file,attachment(parseSpectrumFile("ppm\n1.2","h.csv","nmr_1h"))]),/分开发送/);
  assert.equal(xyzInput([{...file,smiles:"CCO"}]),undefined);
});

test("XYZ count, coordinates, elements and model eligibility are checked before sending", () => {
  const file = structure("3\n\nO 0 0 0\nH 0.75 0.6 0\nH -0.75 0.6 0");
  assert.equal(file.molecule?.formula,"H2O");
  assert.equal(file.molecule?.atom_count,3);
  assert.match(xyzInput([file])!,/^3\nMindSpec XYZ/);
  for (const bad of ["2\ncomment\nH 0 0 0", "3\n\nH 0 0 0\nH 1 0 0\n2\ncomment\nH 1 0 0",
                     "Xx 1 0 0","O NaN 0 0","H 1.0x 0 0","H 1 2 3 4","H -1e50 0 0"]) {
    assert.throws(()=>structure(bad), /XYZ/);
  }
  for (const bad of ["C 0 0 0","C 0 0 0\nH 0 0 0","C 0 0 0\nH 5 0 0","Og 1 0 0\nC 2 0 0",
                     Array.from({length:81},(_,i)=>"C "+i+" 0 0").join("\n")]) {
    assert.throws(()=>xyzInput([structure(bad)]));
  }
});
