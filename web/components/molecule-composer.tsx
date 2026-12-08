"use client";
import { useRef, useState } from "react";
import { Editor } from "ketcher-react";
import { StandaloneStructServiceProvider } from "ketcher-standalone";
import type { Ketcher } from "ketcher-core";
import {
  ArrowDownLeftIcon,
  PaperclipIcon,
  SpinnerGapIcon,
} from "@phosphor-icons/react";
import "ketcher-react/dist/index.css";
import { api, errorMessage } from "@/lib/api";
import { assetUrl } from "@/lib/base-path";
import {
  buildMoleculeFromKetcher,
  resolveMoleculeNameOrSmiles,
} from "@/lib/chemistry-client";
import { setEditorMolecule } from "@/lib/editor";
import type { Attachment } from "@/lib/types";
import { Dialog } from "./dialog";

export default function MoleculeComposer({
  initialSmiles,
  onInsert,
  onAttach,
  onClose,
}: {
  initialSmiles: string;
  onInsert: (smiles: string) => void;
  onAttach: (attachment: Attachment) => void;
  signedIn?: boolean;
  onClose: () => void;
}) {
  const editor = useRef<Ketcher | null>(null);
  const [provider] = useState(() => new StandaloneStructServiceProvider());
  const [smiles, setSmiles] = useState(initialSmiles);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState<"load" | "insert" | "attach" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(!!initialSmiles.trim());

  async function load() {
    if (!editor.current || !smiles.trim() || busy) return;
    setBusy("load");
    setError(null);
    try {
      const resolved = resolveMoleculeNameOrSmiles(smiles);
      await setEditorMolecule(editor.current, resolved);
      setSmiles(resolved);
      setDirty(false);
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(null);
    }
  }

  async function apply(action: "insert" | "attach") {
    if (!editor.current || !ready || busy) return;
    setBusy(action);
    setError(null);
    try {
      if (dirty && smiles.trim()) {
        const resolved = resolveMoleculeNameOrSmiles(smiles);
        await setEditorMolecule(editor.current, resolved);
        setSmiles(resolved);
        setDirty(false);
      }
      const value = (await editor.current.getSmiles()).trim();
      if (!value) throw new Error("请先在画布中绘制一个分子，或输入 SMILES / 分子名");
      if (action === "insert") {
        onInsert(value);
      } else {
        const molblock = await editor.current.getMolfile("v2000").catch(() => "");
        let svg = "";
        try {
          const blob = await editor.current.generateImage(molblock || value, {
            outputFormat: "svg",
            backgroundColor: "#fbfcf8",
          });
          svg = await blob.text();
        } catch {
          svg = "";
        }
        const molecule = buildMoleculeFromKetcher({
          smiles: value,
          molblock,
          svg,
        });
        onAttach(api.createMoleculeAttachment(molecule));
      }
      onClose();
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Dialog
      title="分子编辑器"
      subtitle="画下你的分子，或输入 SMILES / 常见中文分子名（如：阿司匹林、咖啡因、槲皮素）。"
      onClose={() => {
        if (!busy) onClose();
      }}
      wide
    >
      <form
        className="editor-smiles-row"
        onSubmit={(event) => {
          event.preventDefault();
          void load();
        }}
      >
        <label htmlFor="editor-smiles">SMILES / 名称</label>
        <input
          id="editor-smiles"
          aria-label="分子 SMILES 或名称"
          placeholder="例如 CCO、阿司匹林、aspirin"
          value={smiles}
          disabled={!ready || !!busy}
          onChange={(event) => {
            setSmiles(event.target.value);
            setDirty(true);
          }}
        />
        <button
          className="button"
          type="submit"
          disabled={!ready || !!busy || !smiles.trim()}
        >
          {busy === "load" ? "载入中…" : "载入画布"}
        </button>
      </form>
      <div className="ketcher-host">
        <Editor
          disableMacromoleculesEditor
          staticResourcesUrl={assetUrl("/")}
          structServiceProvider={provider}
          errorHandler={(message: string) => setError(message)}
          onInit={(ketcher) => {
            editor.current = ketcher;
            if (initialSmiles.trim()) {
              const resolved = resolveMoleculeNameOrSmiles(initialSmiles);
              void setEditorMolecule(ketcher, resolved)
                .then(() => {
                  setSmiles(resolved);
                  setDirty(false);
                })
                .catch((problem: unknown) => setError(errorMessage(problem)))
                .finally(() => setReady(true));
            } else {
              setReady(true);
            }
          }}
        />
      </div>
      {error && (
        <p className="editor-error error-text" role="alert">
          {error}
        </p>
      )}
      <div className="molecule-editor-footer">
        <span>
          {!ready ? "编辑器加载中…" : "结构准备好后，选择一种方式加入对话"}
        </span>
        <div>
          <button
            type="button"
            className="button"
            disabled={!ready || !!busy}
            onClick={() => void apply("insert")}
          >
            <ArrowDownLeftIcon size={16} />
            插入 SMILES
          </button>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready || !!busy}
            onClick={() => void apply("attach")}
          >
            {busy === "attach" ? (
              <SpinnerGapIcon size={16} className="spin" />
            ) : (
              <PaperclipIcon size={16} />
            )}
            {busy === "attach" ? "正在生成附件…" : "添加为附件"}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
