import assert from "node:assert/strict";
import { test } from "node:test";
import { api, ApiError, TOKENPLAN_BASE, TOKENPLAN_MODEL } from "../lib/api.ts";
import { completedHistory, previousRun, resultSteps, toolAttempts } from "../lib/turns.ts";
import type { Message } from "../lib/types.ts";

const base = "https://mindspec.test";
const id = crypto.randomUUID();
const prior = crypto.randomUUID();

function browser(t: import("node:test").TestContext, fetcher: typeof fetch, model = "", key = "") {
  const globals = {
    window: { location: { hostname: "app.test" } },
    localStorage: { getItem: () => model },
    sessionStorage: { getItem: () => JSON.stringify({
      api_key: key, model: "custom", base_url: "https://custom.test/v1", api_base_override: base,
    }) },
    fetch: fetcher,
  };
  for (const [name, value] of Object.entries(globals)) {
    const old = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
    t.after(() => {
      if (old) Object.defineProperty(globalThis, name, old);
      else Reflect.deleteProperty(globalThis, name);
    });
  }
}

const status = {
  connected: true, server_llm_configured: true,
  default_base_url: TOKENPLAN_BASE, default_model: "Sage-A1.5",
  available_models: ["Sage-A1.5", "intern-s2"], tools: ["nmr.assignment"],
  supports_request_id: true,
};

test("TokenPlan retries a lost receipt with the same request and previous run", async (t) => {
  const requests: string[] = [];
  browser(t, async (url, init) => {
    if (String(url).endsWith("/api/status")) return Response.json(status);
    assert.equal(url, base + "/api/runs");
    requests.push(String(init?.body));
    if (requests.length === 1) throw new TypeError("lost receipt");
    return Response.json({id}, {status: 202});
  });
  const accepted = await api.submitAgentRun("用刚才的峰归属", [], undefined, {run_id:prior, api_base:base});
  assert.deepEqual(accepted, {id,base});
  assert.equal(requests.length, 2);
  assert.equal(requests[0], requests[1]);
  const body = JSON.parse(requests[0]);
  assert.equal(body.model, "Sage-A1.5");
  assert.equal(body.previous_run_id, prior);
  assert.equal(body.provider, undefined);
  assert.match(body.request_id, /^[0-9a-f-]{36}$/);
});

for (const [requested, expected] of [["intern-s2", "intern-s2"], ["obsolete", TOKENPLAN_MODEL]]) {
  test("managed model selection " + requested + " stays on the configured endpoint", async (t) => {
    browser(t, async (url, init) => {
      if (String(url).endsWith("/api/status")) return Response.json(status);
      const body = JSON.parse(String(init?.body));
      assert.equal(body.model, expected);
      assert.equal(body.provider, undefined);
      assert.equal(body.previous_run_id, undefined);
      return Response.json({id});
    }, requested);
    await api.submitAgentRun("hello", [], undefined, {run_id:prior,api_base:"https://other.test"});
  });
}

test("explicit custom API settings keep the user's own model and endpoint together", async (t) => {
  browser(t, async (url, init) => {
    if (String(url).endsWith("/api/status")) return Response.json(status);
    const body = JSON.parse(String(init?.body));
    assert.equal(body.model, undefined);
    assert.deepEqual(body.provider, {model:"custom", base_url:"https://custom.test/v1",api_key:"test-only"});
    return Response.json({id});
  }, TOKENPLAN_MODEL, "test-only");
  await api.submitAgentRun("hello", []);
});

for (const [canRetry, code] of [[false, 502], [true, 400], [true, 429]] as const) {
  test("no unsafe retry for " + code + " with request support " + canRetry, async (t) => {
    let posts = 0;
    browser(t, async (url) => {
      if (String(url).endsWith("/api/status")) return Response.json({...status,supports_request_id:canRetry});
      posts++;
      return Response.json({error:"busy"}, {status:code});
    });
    await assert.rejects(api.submitAgentRun("hello", []), (e) => e instanceof ApiError && e.status === code);
    assert.equal(posts, 1);
  });
}

test("polling rejects mismatched jobs, broken JSON and empty successes", async (t) => {
  const responses = [
    Response.json({id:prior,status:"completed",result:{answer:"other"}}),
    Response.json({id,status:"completed",result:{}}),
    Response.json({id,status:"completed",result:{answer:{}}}),
    new Response("<html>offline</html>"),
  ];
  browser(t, async () => responses.shift()!);
  while (responses.length) await assert.rejects(api.getRun(id, undefined, base), ApiError);
});

test("conversation history pairs accepted turns, skips cancelled replies and keeps the last four", () => {
  const messages: Message[] = [];
  for (let i = 0; i < 7; i++) {
    const fields = {created_at:"",attachments:[],tool_calls:[]};
    messages.push({...fields,id:"u"+i,content:"u"+i,role:"user",status:"completed"});
    messages.push({...fields,id:"a"+i,content:"a"+i,role:"assistant",status:i===5 ? "failed":"completed"});
  }
  assert.deepEqual(completedHistory(messages).map(m=>m.content),["u2","a2","u3","a3","u4","a4","u6","a6"]);
});

test("a rejected upload, interrupted turn or unresolved clarification cannot revive an older sample", () => {
  const old: Message = {role:"assistant", id:"old", attachments:[], tool_calls:[], content:"CCO",
    created_at:"", status:"completed", meta:{run_id:prior,api_base:base}};
  const question: Message = {...old, role:"user", id:"new", meta:undefined, content:"another sample"};
  const answer: Message = {...old, id:"reply", content:"explanation", meta:undefined};
  assert.deepEqual(previousRun([old,question,answer]),old.meta);
  assert.equal(previousRun([old,question,{...answer,status:"failed"}]),undefined);
  assert.equal(previousRun([old,question,{...answer,meta:{transport:"Input clarification"}}]),undefined);
  for (const kind of ["spectrum","molecule"] as const) {
    const sample: Message = {...question,attachments:[{kind,name:"test",size:2,id:"file"}]};
    assert.equal(previousRun([old,sample,answer]),undefined);
    const saved = {run_id:id,api_base:base,transport:"Input clarification"};
    assert.deepEqual(previousRun([old,sample,{...answer,meta:saved}]),saved);
    assert.deepEqual(previousRun([old,sample,{...answer,meta:saved,status:"failed"}]),saved);
  }
});

test("read-only recovery does not send a prompt, provider key or another submission", async (t) => {
  const rid = crypto.randomUUID();
  const paths: string[] = [];
  browser(t, async (url, init) => {
    paths.push(String(url));
    assert.equal(init?.method ?? "GET", "GET");
    assert.equal(init?.body, undefined);
    return Response.json({ request_id: rid, id, status: "running" });
  }, "intern-s2", "test-only");
  const signal = new AbortController().signal;
  assert.deepEqual(await api.recoverRun(base, id, undefined, signal), { base, id });
  assert.deepEqual(await api.recoverRun(base, null, rid, signal), { base, id });
  assert.deepEqual(paths, [base + "/api/submissions/" + rid]);
});

test("recovery refuses a different service, a mismatched receipt and invalid identifiers", async (t) => {
  let lookups = 0;
  browser(t, async () => {
    lookups++;
    return Response.json({ request_id: crypto.randomUUID(), id });
  });
  const signal = new AbortController().signal;
  await assert.rejects(api.recoverRun("https://other.test", id, prior, signal), ApiError);
  await assert.rejects(api.recoverRun(base, null, "invalid", signal), ApiError);
  assert.equal(lookups, 0);
  await assert.rejects(api.recoverRun(base, null, prior, signal), ApiError);
  assert.equal(lookups, 1);
});

test("an expired receipt stays expired, even when the user has custom provider settings", async (t) => {
  const requests: string[] = [];
  browser(t, async (url, init) => {
    requests.push(String(url));
    assert.equal(init?.body, undefined);
    return Response.json({error:"not found"}, {status:404});
  }, "", "test-only");
  await assert.rejects(api.recoverRun(base, null, prior, new AbortController().signal),
    (e) => e instanceof ApiError && e.status === 404);
  assert.deepEqual(requests, [base + "/api/submissions/" + prior]);
});

test("a receipt is recoverable before POST and all retries use that exact submission", async (t) => {
  const posts: string[] = [];
  let saved = "";
  browser(t, async (url, init) => {
    if (String(url).endsWith("/api/status")) {
      return Response.json({...status, supports_submission_lookup: true});
    }
    if (String(url).includes("/api/submissions/")) {
      assert.equal(url, base + "/api/submissions/" + saved);
      return Response.json({request_id:saved, id});
    }
    posts.push(String(init?.body));
    assert.ok(saved);
    assert.equal(JSON.parse(posts.at(-1)!).request_id, saved);
    throw new TypeError("lost receipt");
  });
  const result = await api.submitAgentRun("test", [], undefined, undefined, (service, requestId) => {
    assert.equal(service, base);
    assert.equal(saved, "");
    saved = requestId;
  });
  assert.deepEqual(result, {base,id});
  assert.equal(posts.length, 3);
  assert.equal(new Set(posts).size, 1);
});

test("uploaded spectra are submitted separately from the prompt only on supporting services", async t => {
  let supported = false;
  let posts = 0;
  const spectra = {nmr_h:{domain:"experimental" as const,values:[1.187654,3.654321]}};
  browser(t, async (url,init) => {
    if (String(url).endsWith("/api/status")) return Response.json({...status,supports_spectrum_inputs:supported});
    const body = JSON.parse(String(init?.body));
    posts++;
    assert.deepEqual(body.spectra,spectra);
    assert.equal(body.prompt,"氢谱归属");
    assert.equal(body.model,"Sage-A1.5");
    return Response.json({id});
  });
  const send = () => api.submitAgentRun("氢谱归属",[],undefined,undefined,undefined,spectra);
  await assert.rejects(send(), /无法接收完整谱图/);
  assert.equal(posts,0);
  supported=true;
  await send();
  assert.equal(posts,1);
});

test("XYZ requires an advertised transport, independent of spectrum support", async (t) => {
  const xyz="2\nMindSpec XYZ\nH 0 0 0\nH 0.7456789 0 0";
  let supported=false, posts=0;
  browser(t, async (url,init) => {
    if (String(url).endsWith("/api/status"))
      return Response.json({...status,supports_spectrum_inputs:true,supports_xyz_inputs:supported});
    const body = JSON.parse(String(init?.body));
    posts++;
    assert.equal(body.xyz,xyz);
    assert.equal(body.prompt,"预测红外");
    assert.equal(body.model,"Sage-A1.5");
    return Response.json({id});
  });
  const send = () => api.submitAgentRun("预测红外",[],undefined,undefined,undefined,undefined,xyz);
  await assert.rejects(send(), /无法接收 XYZ/);
  assert.equal(posts,0);
  supported=true;
  await send();
  assert.equal(posts,1);
});

test("a failed attempt stays separate from a later success for the same molecule", () => {
  const task = "vibrational.dipole";
  const first = {id:"a",name:task,args:{smiles:"CCO"}};
  const events = [
    {type:"tool_start",data:first},
    {type:"tool_error",data:{id:"a",name:task,error:"timed out",elapsed_seconds:1.25}},
    {type:"tool_start",data:{...first,id:"b"}},
    {type:"tool_end",data:{id:"b",name:task,result:{dipole:2.1},cache_hit:true}},
    {type:"tool_end",data:{id:"validation",name:"spectra_validate",result:{valid:false,error:"supply peaks"}}},
    {type:"tool_start",data:{id:"c",name:"uvvis.forward"}},
  ];
  const live = toolAttempts(events,false);
  assert.deepEqual(live.map(t=>t.status),["failed","completed","failed","running"]);
  assert.equal(live[0].error,"timed out");
  assert.equal(live[0].elapsed_seconds,1.25);
  assert.equal(live[1].cache_hit,true);
  assert.equal(live[2].error,"supply peaks");
  assert.equal(toolAttempts(events,true)[3].status,"interrupted");
  assert.equal(toolAttempts([events[0],{type:"tool_error",data:{name:"spectra_predict",error:"legacy"}}],true)[0].error,"legacy");
});

test("task failures, skipped conditions and repeated tasks do not shift result subjects", () => {
  const task = "nmr.forward.13C";
  const response = resultSteps({
    tasks:[task,task], results:[{ppm:12.5},{ppm:123.75}],
    task_outcomes:[
      {task,status:"completed",inputs:{smiles:"CCO",solvent:"CDCl3",peaks_ppm:[99]}},
      {task,status:"failed",inputs:{smiles:"CCN"},error:"invalid spectrum"},
      {task:"nmr.assignment",status:"skipped",reason:"condition false"},
      {task,status:"completed",inputs:{smiles:"c1ccccc1",solvent:"DMSO"}},
    ],
  });
  assert.deepEqual(response.steps.map(s=>s.resultIndex),[0,undefined,undefined,1]);
  assert.deepEqual(response.steps.map(s=>s.subject),["CCO · CDCl3","CCN",undefined,"c1ccccc1 · DMSO"]);
  assert.equal(response.steps[2].detail,"condition false");
  assert.equal(response.results[1].ppm,123.75);
  assert.ok(!JSON.stringify(response.steps).includes("peaks_ppm"));
  assert.ok(response.incomplete);
  assert.equal(resultSteps({task_outcomes:[{task,status:"skipped",reason:"condition false"}]}).incomplete,false);
});

test("a missing or mismatched result never borrows the next card's label", () => {
  const legacy = resultSteps({tasks:["a","b"],results:[null!,{value:2}]});
  assert.equal(legacy.incomplete,true);
  assert.deepEqual(legacy.results,[{value:2}]);
  assert.equal(legacy.steps[0].status,"failed");
  assert.equal(legacy.steps[1].resultIndex,0);
  assert.equal(legacy.steps[1].task,"b");
  const bad = resultSteps({tasks:["b"],results:[{value:2}],task_outcomes:[{task:"a",status:"completed"}]});
  assert.equal(bad.results.length,0);
  assert.equal(bad.incomplete,true);
  assert.equal(resultSteps({task:"a",result:{value:1}}).steps[0].task,"a");
  assert.equal(resultSteps({answer:"no tools"}).steps.length,0);
});

test("unmatched results are available as raw data without assigning them to a molecule", () => {
  const task = "nmr.forward.13C";
  const outcomes = ["CCO","c1ccccc1"].map(smiles => ({task, status:"completed" as const, inputs:{smiles}}));
  for (const results of [[{ppm:128}], [{ppm:18},{ppm:59},{ppm:128}]]) {
    for (const task_outcomes of [outcomes, undefined]) {
      const parsed = resultSteps({tasks:[task,task],task_outcomes,results});
      assert.ok(parsed.incomplete);
      assert.ok(parsed.steps.every(row => row.status === "failed" && row.resultIndex == null));
      assert.deepEqual(parsed.results,[]);
      assert.deepEqual(parsed.unassigned,results);
    }
  }
  const conflict = resultSteps({tasks:["a","c"],task_outcomes:[
    {task:"a",status:"completed"},{task:"b",status:"completed"}],results:[{x:1},{x:2}]});
  assert.deepEqual(conflict.results,[{x:1}]);
  assert.deepEqual(conflict.unassigned,[{x:2}]);
});
