import type { LiveRunResponse } from "./api.ts";
import type { Message, ResultStep, ToolRecord } from "./types.ts";

// Text-only discussion can refer back to the last calculation. A newer upload
// starts a new sample even if validation failed before a run ID was saved.
export function previousRun(messages: Message[]) {
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message.role === "user") {
      if (message.attachments?.length) return undefined;
      continue;
    }
    if (message.meta?.run_id) return message.meta;
    if (message.status !== "completed" || message.meta?.transport === "Input clarification")
      return undefined;
  }
  return undefined;
}

// Keep each accepted question paired with its own reply, including after cancellation.
export function completedHistory(messages: Message[]) {
  const turns: Pick<Message, "role" | "content">[] = [];
  for (let i = 1; i < messages.length; i++) {
    const question = messages[i - 1], answer = messages[i];
    if (question.role !== "user" || answer.role !== "assistant"
        || question.status !== "completed" || answer.status !== "completed"
        || !question.content.trim() || !answer.content.trim()) continue;
    turns.push({role: "user", content: question.content}, {role: "assistant", content: answer.content});
  }
  return turns.slice(-8);
}

function record(value: unknown): value is Record<string, unknown> {
  return value != null && typeof value === "object" && !Array.isArray(value);
}

function label(value: unknown) {
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

export function toolAttempts(events: LiveRunResponse["events"], terminal: boolean): ToolRecord[] {
  const calls = new Map<string, ToolRecord>();
  for (const event of events || []) {
    if (!event || !record(event.data)) continue;
    const data = event.data;
    const name = label(data.name);
    let id = label(data.id);
    if (event.type === "tool_start") {
      id ||= "start_" + calls.size;
      calls.set(id, {id, name:name || "tool", status:"running", args:record(data.args) ? data.args : {}});
      continue;
    }
    if (event.type !== "tool_end" && event.type !== "tool_error") continue;
    if (!id) {
      // Older services omitted IDs on errors and used "spectra_predict" for worker failures.
      const open = [...calls.values()].filter(t => t.status === "running");
      const matching = open.filter(t => t.name === name || t.args.task === name);
      if (matching.length === 1) id = matching[0].id;
      else if (open.length === 1 && name === "spectra_predict") id = open[0].id;
    }
    id ||= "event_" + calls.size;
    const previous = calls.get(id);
    const result = record(data.result) ? data.result : undefined;
    const invalid = result?.valid === false || result?.completed === false || !!result?.error;
    const failed = event.type === "tool_error" || invalid;
    calls.set(id, {
      id, name:previous?.name || name || "tool", args:previous?.args || {},
      status:data.interrupted === true ? "interrupted" : failed ? "failed" : "completed",
      elapsed_seconds:typeof data.elapsed_seconds === "number" ? data.elapsed_seconds : undefined,
      cache_hit:data.cache_hit === true, result,
      error:label(data.error) || label(result?.error) || (invalid ? "输入校验或计算未通过。" : undefined),
    });
  }
  return [...calls.values()].map(call => terminal && call.status === "running"
    ? {...call, status:"interrupted", error:"任务已结束，未收到这次调用的完整记录。"} : call);
}

// Keep just the identifying fields. Do not duplicate large spectra, XYZ or candidate arrays in chat metadata.
function subject(inputs?: Record<string, unknown>, result?: Record<string, unknown>) {
  const value = record(result?.result) ? result.result : result;
  const structure = label(inputs?.smiles) || label(value?.smiles) ||
    (value?.coordinate_method === "XYZ · uploaded conformer" && label(value.formula)
      ? label(value.formula) + " · XYZ" : undefined);
  const solvent = label(inputs?.solvent) || label(value?.solvent);
  const conditions = [label(inputs?.instrument), label(inputs?.adduct),
    typeof inputs?.collision_energy === "number" ? inputs.collision_energy + " eV" : undefined];
  return [structure, label(inputs?.nucleus), solvent, ...conditions].filter(Boolean).join(" · ") || undefined;
}

// Only completed outcomes consume a slot in the returned results array. Keep the original
// position until after validation so a missing result cannot shift the labels on later cards.
export function resultSteps(response: NonNullable<LiveRunResponse["result"]>) {
  const values = response.results?.length ? response.results : response.result ? [response.result] : [];
  const outcomes = response.task_outcomes || [];
  const tasks = response.tasks || [];
  const results: Record<string, unknown>[] = [];
  const unassigned: unknown[] = [];
  const steps: ResultStep[] = [];
  const expected = outcomes.length ? outcomes.filter(row => row.status === "completed").length : tasks.length;
  // A null slot preserves the order. A shorter or longer array does not tell us
  // which molecule lost or gained a result, even if all task names are identical.
  const ambiguous = !!(outcomes.length || tasks.length) && expected !== values.length;
  let cursor = 0;
  let incomplete = false;
  function collect(task: string, inputs?: Record<string, unknown>) {
    const index = cursor++;
    const result = values[index];
    const conflict = ambiguous || (!!task && !!tasks[index] && tasks[index] !== task);
    if (!record(result) || !Object.keys(result).length || conflict) {
      if (result != null) unassigned.push(result);
      steps.push({task, subject:subject(inputs), status:"failed", detail:ambiguous
        ? "结果数量与执行记录不一致，无法确认结果归属。" : conflict
        ? "工具名称与执行记录不一致，无法确认结果归属。" : "缺少有效的计算结果。"});
      incomplete = true;
      return;
    }
    steps.push({task:task || label(result.task) || "", status:"completed",
      subject:subject(inputs, result), resultIndex:results.length});
    results.push(result);
  }
  for (const row of outcomes) {
    if (row.status === "completed") collect(row.task, row.inputs);
    else {
      if (row.status === "failed") incomplete = true;
      steps.push({task:row.task, subject:subject(row.inputs), status:row.status,
        detail:label(row.error) || label(row.reason)});
    }
  }
  if (outcomes.length && cursor < values.length) {
    incomplete = true;
    unassigned.push(...values.slice(cursor));
    steps.push({task:"", status:"failed", detail:"存在无法对应到执行记录的结果，请核对工具记录。"});
  } else if (!outcomes.length) {
    while (cursor < Math.max(tasks.length, values.length)) collect(tasks[cursor] || label(response.task) || "");
  }
  return {results, steps, incomplete, unassigned};
}
