export const meta = {
  name: "calcify-phase",
  description:
    "Run one calcify phase: plan and refute, then plan each epic and take every story through its review track, stacked PR, green CI and merge; stop at the phase gate",
  whenToUse:
    "Dan says to start or resume a calcify phase. args: { phase, phaseEpic, repo, loopDir }. Before each run, copy loopDir/light.js and loopDir/workflow.js into repo/.worktrees/.loop/: workflow() only loads scripts inside the working directory.",
  phases: [
    { title: "Preflight" },
    { title: "Phase plan", detail: "contract, phase test, epic order; refuted" },
    { title: "Epics", detail: "epic plan, refute, load stories", model: "opus" },
    { title: "Stories", detail: "full or light track per story" },
    { title: "Ship", detail: "stacked PR, CI to green, merge in order", model: "sonnet" },
    { title: "Gate", detail: "phase test on main, report, stop for Dan" },
  ],
};

// args: { phase: 1, phaseEpic: "calcify-num", repo: "/home/dan/workspace/calcify",
//         loopDir: "/home/dan/.claude/skills/dans-implement-review-loop", defaultBranch?: "main" }
//         loopScripts?: where the caller staged copies of loopDir's light.js and workflow.js
// Nothing here touches the filesystem: every git, gh and bd step is an agent's.
// workflow() only loads a scriptPath inside the working directory, so the loop's
// scripts run from copies in the ignored .worktrees/.loop, refreshed before each run.
const { phase: N, phaseEpic, repo, loopDir, defaultBranch = "main" } = args;
const loopScripts = args.loopScripts || `${repo.replace(/\/$/, "")}/.worktrees/.loop`;
const MAX_REFUTE_ROUNDS = 2;
const MAX_RED_CI_ROUNDS = 3;

const rel = {
  config: ".claude/review-loop.md",
  design: "docs/design/2026-11-21-caldav-storage.md",
  breakdown: "docs/design/2026-12-29-implementation-breakdown.md",
  phasePlan: `docs/plans/phase-${N}/README.md`,
  epicPlan: (id) => `docs/plans/phase-${N}/${id}.md`,
  decisions: (id) => `docs/decisions/phase-${N}/${id}.md`,
  report: `docs/reports/phase-${N}.md`,
};
const at = (root, p) => `${root.replace(/\/$/, "")}/${p}`;
const worktreeOf = (id) => at(repo, `.worktrees/${id}`);

const house = `Repo: ${repo} (main checkout, branch ${defaultBranch}). Calcify phase ${N}, phase epic ${phaseEpic}.
Repo config: ${at(repo, rel.config)}: its commit format, trailers and never-commit list apply to every commit you make.
Run every bd command from ${repo}. Never force-push, never rewrite pushed history, never push to ${defaultBranch} except the doc commits this prompt asks for.`;

// One agent at a time in the main checkout, so commits and worktree changes never collide.
let mainLock = Promise.resolve();
const inMain = (fn) => {
  const run = mainLock.then(fn, fn);
  mainLock = run.then(
    () => undefined,
    () => undefined,
  );
  return run;
};

const ops = (prompt, label, schema, ph = "Ship") =>
  agent(`${house}\n${prompt}`, { label, phase: ph, model: "sonnet", schema });

// ---------- schemas ----------
const STORY = {
  type: "object",
  properties: {
    key: { type: "string", description: "short stable key, e.g. S1" },
    title: { type: "string" },
    description: { type: "string" },
    acceptance: { type: "string", description: "acceptance criteria, each checkable by a test" },
    track: {
      type: "string",
      enum: ["full", "light"],
      description: "light only for scaffolding, types, config and similar changes with nothing worth a fight",
    },
  },
  required: ["key", "title", "description", "acceptance", "track"],
};
const PREFLIGHT = {
  type: "object",
  properties: {
    ok: { type: "boolean" },
    problems: { type: "array", items: { type: "string" } },
    epics: {
      type: "array",
      items: {
        type: "object",
        properties: { id: { type: "string" }, title: { type: "string" }, lane: { type: "string" } },
        required: ["id", "title", "lane"],
      },
    },
  },
  required: ["ok", "problems", "epics"],
};
const PHASE_PLAN = {
  type: "object",
  properties: {
    units: {
      type: "array",
      description:
        "every epic of the phase, plus a phase-test unit; in a sensible start order",
      items: {
        type: "object",
        properties: {
          id: { type: "string", description: "the epic's bead id, or phase-test" },
          parent: { type: "string", description: "bead the unit's stories go under" },
          lane: { type: "string", enum: ["Storage", "Domain", "Server", "Ops"] },
          after: {
            type: "array",
            items: { type: "string" },
            description: "unit ids that must be fully merged first, including the previous unit in the same lane",
          },
          stories: {
            type: "array",
            items: STORY,
            description: "only for the contract and phase-test units; empty for every other epic, which plans itself later",
          },
        },
        required: ["id", "parent", "lane", "after", "stories"],
      },
    },
    phaseTestCommand: { type: "string", description: "the command that runs the phase test" },
  },
  required: ["units", "phaseTestCommand"],
};
const REFUTE = {
  type: "object",
  properties: {
    verdict: { type: "string", enum: ["sound", "revise"] },
    findings: {
      type: "array",
      items: {
        type: "object",
        properties: {
          title: { type: "string" },
          detail: { type: "string" },
          designChange: {
            type: "boolean",
            description: "true only when fixing it would change the design doc itself",
          },
        },
        required: ["title", "detail", "designChange"],
      },
    },
  },
  required: ["verdict", "findings"],
};
const EPIC_PLAN = {
  type: "object",
  properties: { stories: { type: "array", items: STORY, description: "in stack order; each one PR" } },
  required: ["stories"],
};
const LOADED = {
  type: "object",
  properties: {
    ids: {
      type: "array",
      items: {
        type: "object",
        properties: { key: { type: "string" }, id: { type: "string" } },
        required: ["key", "id"],
      },
    },
  },
  required: ["ids"],
};
const STARTED = {
  type: "object",
  properties: {
    ok: { type: "boolean" },
    worktree: { type: "string" },
    branch: { type: "string" },
    baseRef: { type: "string", description: "absolute sha the story's diff starts from" },
    task: { type: "string", description: "the task text built from the bead and its epic" },
    error: { type: "string" },
  },
  required: ["ok", "worktree", "branch", "baseRef", "task"],
};
const CI = {
  type: "object",
  properties: {
    pr: { type: "number" },
    state: { type: "string", enum: ["green", "red", "error"] },
    failures: { type: "string", description: "for red: the failing checks and the key lines of their logs" },
  },
  required: ["pr", "state"],
};
const MERGED = {
  type: "object",
  properties: {
    merged: { type: "boolean" },
    state: { type: "string", enum: ["merged", "red", "conflict", "error"] },
    failures: { type: "string" },
    mergeSha: { type: "string" },
  },
  required: ["merged", "state"],
};
const GATE = {
  type: "object",
  properties: {
    passed: { type: "boolean" },
    reportPath: { type: "string" },
    summary: { type: "string" },
  },
  required: ["passed", "reportPath", "summary"],
};

// ---------- plan + refute, shared by the phase and each epic ----------
const planAndRefute = async ({ what, planPath, planPrompt, schema, ph }) => {
  let plan = await agent(planPrompt(null), { label: `plan ${what}`, phase: ph, schema });
  if (!plan) return { ok: false, reason: `planning ${what} failed` };
  for (let round = 1; round <= MAX_REFUTE_ROUNDS; round++) {
    const refute = await agent(
      `${house}
You have no stake in this plan: attack it. Read ${at(repo, planPath)}, the design ${at(repo, rel.design)}, section 2 to 6 of ${at(repo, rel.breakdown)}, and the code on ${defaultBranch}.
Plan for ${what}, as structured data:
${JSON.stringify(plan, null, 2)}
Look for: anything that contradicts the design; a design section the plan should cover and doesn't; work that crosses lane boundaries (section 3); acceptance criteria no test can check; more than this step needs; stories that are not one reviewable PR each; a light track on a story that deserves full scrutiny. Read-only: change nothing.
Verdict "sound" if nothing is worth another round.`,
      { label: `refute ${what} ${round}`, phase: ph, schema: REFUTE },
    );
    if (!refute) return { ok: false, reason: `refuting ${what} failed` };
    const designChanges = refute.findings.filter((f) => f.designChange);
    if (designChanges.length)
      return { ok: false, reason: "design change", designChanges, plan };
    if (refute.verdict === "sound") break;
    const revised = await agent(planPrompt(refute.findings), {
      label: `revise ${what} ${round}`,
      phase: ph,
      schema,
    });
    if (!revised) return { ok: false, reason: `revising ${what} failed` };
    plan = revised;
  }
  return { ok: true, plan };
};

// ---------- preflight ----------
phase("Preflight");
const pre = await ops(
  `Preflight, read-only except bd dolt pull and git fetch:
- bd dolt pull; git fetch origin.
- The main checkout is on ${defaultBranch}, clean, and equal to origin/${defaultBranch}.
- CI on origin/${defaultBranch} head is green (gh run list --branch ${defaultBranch} --limit 5).
- If phase ${N - 1} exists, its report ${`docs/reports/phase-${N - 1}.md`} exists on ${defaultBranch}; phase 0 runs alongside phase 1, so skip this check for phase 1.
- gh auth status works and can push to origin.
List the child epics of ${phaseEpic} (bd show ${phaseEpic} --json, then each child) with their lane label. ok is true only when every check passes.`,
  "preflight",
  PREFLIGHT,
  "Preflight",
);
if (!pre) return { outcome: "failed", stage: "preflight" };
if (!pre.ok) return { outcome: "preflight failed", problems: pre.problems };

// ---------- phase plan ----------
phase("Phase plan");
const phasePlanPrompt = (findings) => `${house}
You plan phase ${N} at the phase level only. Read the design ${at(repo, rel.design)}, the breakdown ${at(repo, rel.breakdown)} (phase ${N}, its epics, sections 3 to 6) and these epics:
${JSON.stringify(pre.epics, null, 2)}
Write ${at(repo, rel.phasePlan)} (create the folder; do not commit) with:
- the contract: the model types, route shapes and event shapes this phase agrees on, owned by the Domain lane;
- the phase test from breakdown section 2, as a test in its own suite that drives calcify only over HTTP, and the command that runs it;
- each epic's lane and what it waits on, with a line on why.
Do not break epics into stories, except two units you plan in full: the contract (its epic if one exists, light track) and a "phase-test" unit in the Ops lane (parent ${phaseEpic}, one full-track story that writes the failing phase test). Every other epic waits on the contract unit.
${findings ? `Revise your plan file and output for these refute findings, and say in the file how each was handled:\n${JSON.stringify(findings, null, 2)}` : ""}`;
const phasePlanned = await planAndRefute({
  what: `phase ${N}`,
  planPath: rel.phasePlan,
  planPrompt: phasePlanPrompt,
  schema: PHASE_PLAN,
  ph: "Phase plan",
});
if (!phasePlanned.ok)
  return { outcome: phasePlanned.reason === "design change" ? "stopped: design change" : "failed", ...phasePlanned };
const { units, phaseTestCommand } = phasePlanned.plan;

await inMain(() =>
  ops(
    `Commit ${rel.phasePlan} alone to ${defaultBranch} (git pull --rebase first) and push. Plain text answer: the commit sha.`,
    "commit phase plan",
    undefined,
    "Phase plan",
  ),
);
log(`phase plan committed: ${units.length} units`);

// ---------- loading stories ----------
const loadStories = (unit, stories) =>
  inMain(() =>
    ops(
      `Create these stories as beads under ${unit.parent}, in this order:
${JSON.stringify(stories, null, 2)}
For each: bd create --type=task --parent=${unit.parent} --title=<title> --description=<description> --acceptance=<acceptance> --labels=phase:${N},lane:${unit.lane.toLowerCase()},review:<track>.
Then make each story block the next one (bd dep add <next> <previous>), so bd ready gives the stack order. Then bd dolt push.
Return each story key with its new bead id.`,
      `load ${unit.id} stories`,
      LOADED,
      "Epics",
    ),
  );

// ---------- one story ----------
const loopArgs = (s, started, unit) => {
  const wt = started.worktree;
  return {
    repo: wt,
    baseRef: started.baseRef,
    defaultBranch,
    taskId: s.id,
    task: started.task,
    decisionsPath: at(wt, rel.decisions(unit.id)),
    rubricPath: `${loopDir}/rubric.md`,
    configPath: at(wt, rel.config),
    settledPaths: [at(wt, rel.design), at(wt, rel.phasePlan), at(wt, rel.epicPlan(unit.id))],
  };
};

const settled = (r) =>
  r && ["approved", "approved without final review", "settled by triage"].includes(r.outcome);

const escalate = (s, headline, detail) =>
  ops(
    `Story ${s.id} is escalated to Dan: ${headline}
bd update ${s.id} --append-notes "Phase workflow escalated: ${headline}"; bd label add ${s.id} human.
Then send Dan a push notification (find the PushNotification tool with ToolSearch; skip silently if there is none): "Calcify phase ${N}: ${s.id} escalated: ${headline}".
Details for the notes, verbatim:
${detail}`,
    `escalate ${s.id}`,
  );

// Runs a story's review track in its worktree. Returns the loop result plus the start info.
const buildStory = async (s, unit, parentBranch) => {
  const started = await inMain(() =>
    ops(
      `Start story ${s.id}.
- bd show ${s.id} --json; stop with ok false if it is closed or blocked by anything other than ${parentBranch ? "the story it stacks on" : "nothing"}.
- bd update ${s.id} --claim.
- git fetch origin; git worktree add ${worktreeOf(s.id)} -b claude/${s.id}-<short slug of the title> ${parentBranch ? `origin/${parentBranch}` : `origin/${defaultBranch}`}.
- baseRef is ${parentBranch ? `the sha of origin/${parentBranch}` : `git merge-base HEAD origin/${defaultBranch}`}, as a full sha.
- task: the bead's title, description, acceptance criteria, design and notes, then the parent epic's title and description, as plain text.`,
      `start ${s.id}`,
      STARTED,
      "Stories",
    ),
  );
  if (!started || !started.ok) return { ok: false, reason: started ? started.error : "start failed" };
  const a = loopArgs(s, started, unit);
  let result;
  // A throw here is the workflow's own fault (unreadable script, syntax error), not the
  // story's: report it as fatal so the run stops with the error instead of escalating.
  try {
    if (s.track === "light") {
      result = await workflow({ scriptPath: `${loopScripts}/light.js` }, a);
      if (result && result.outcome === "promote") {
        log(`${s.id}: light review promoted it to the full loop (${result.reason})`);
        result = await workflow({ scriptPath: `${loopScripts}/workflow.js` }, { ...a, startAt: "review" });
      }
    } else {
      result = await workflow({ scriptPath: `${loopScripts}/workflow.js` }, a);
    }
  } catch (e) {
    return { ok: false, fatal: `${s.id}: review loop did not run: ${e && e.message ? e.message : e}` };
  }
  if (!settled(result)) {
    const headline = result
      ? `${result.outcome}${result.reason ? `: ${result.reason}` : ""}${result.stage ? ` at ${result.stage}` : ""}`
      : "loop died";
    await escalate(
      s,
      headline,
      (result && result.triage && result.triage.escalationReport) || JSON.stringify(result || {}).slice(0, 4000),
    );
    return { ok: false, reason: headline, started, result };
  }
  return { ok: true, started, result };
};

const deferredOf = (result) =>
  ((result && result.cycles) || [])
    .flatMap((c) =>
      c.review.findings.map((f) => ({ f, d: c.triage.decisions.find((x) => x.findingId === f.id) })),
    )
    .filter((x) => x.d && x.d.disposition === "defer")
    .map((x) => ({ title: x.f.title, refs: x.f.refs, observation: x.f.observation, risk: x.f.risk, reasoning: x.d.reasoning }));

const designGapsOf = (result) =>
  ((result && result.review && result.review.findings) || [])
    .filter((f) => /design gap/i.test(`${f.smell} ${f.title}`))
    .map((f) => `${f.title} (${f.refs})`);

const PUSHED = {
  type: "object",
  properties: { ok: { type: "boolean" }, pr: { type: "number" }, error: { type: "string" } },
  required: ["ok", "pr"],
};

// Push and open the stacked PR, without waiting for CI. Returns { ok, pr }.
const pushStory = (s, built, parentBranch) => {
  const { started, result } = built;
  const deferred = deferredOf(result);
  return ops(
    `Ship story ${s.id} from its worktree ${started.worktree} (branch ${started.branch}).
- bd update ${s.id} --append-notes "Review: ${result.outcome}, ${(result.cycles || []).length} cycles."
${deferred.length ? `- File each deferred finding as a bead: bd create --type=task --priority=3 --deps discovered-from:${s.id} --title=<title> --description=<observation, risk, reasoning, refs>:\n${JSON.stringify(deferred, null, 2)}` : ""}
- git push -u origin ${started.branch}.
- gh pr create --base ${parentBranch || defaultBranch} --head ${started.branch}, titled with the story's title. Body: the bead id, the acceptance criteria, the review outcome, and "Stacked on ${parentBranch || defaultBranch}". Then add marchese29 as assignee (gh pr edit --add-assignee).
Do not wait for checks. Return the PR number.`,
    `PR ${s.id}`,
    PUSHED,
  );
};

// Take a pushed PR to green. Returns { ok, pr }.
const greenStory = async (s, built, pr) => {
  const { started } = built;
  let ci = await ops(
    `Wait for the checks on PR ${pr} (story ${s.id}): gh pr checks ${pr} --watch. Report green, or red with the failing checks and the key log lines (gh run view --log-failed).`,
    `CI ${s.id}`,
    CI,
  );
  for (let round = 1; ci && ci.state === "red"; round++) {
    if (round > MAX_RED_CI_ROUNDS) {
      await escalate(s, `CI red after ${MAX_RED_CI_ROUNDS} rounds`, ci.failures || "");
      return { ok: false, reason: "CI red", pr: ci.pr };
    }
    const fixed = await agent(
      `Repo: ${started.worktree} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(started.worktree, rel.config)}.
CI failed on PR ${ci.pr}. Fix only what failed, as new commits (never amend or rebase: the branch is pushed), and re-run only the failing checks locally:
${ci.failures}`,
      { label: `CI fix ${s.id} ${round}`, phase: "Ship", agentType: "dans-loop-implementer" },
    );
    if (!fixed) return { ok: false, reason: "CI fix died", pr: ci.pr };
    ci = await ops(
      `In ${started.worktree}: git push origin ${started.branch}, then gh pr checks ${ci.pr} --watch. Report green, or red with failing checks and key log lines.`,
      `CI ${s.id} ${round + 1}`,
      CI,
    );
  }
  if (!ci || ci.state !== "green") {
    await escalate(s, `CI check ${ci ? ci.state : "agent died"} on PR ${pr}`, (ci && ci.failures) || "");
    return { ok: false, reason: "CI check failed", pr };
  }
  return { ok: true, pr };
};

// Merge after the story below it merged. Returns { ok }.
const mergeStory = async (s, built, shipped) => {
  const { started } = built;
  let m = await ops(
    `Merge story ${s.id}: PR ${shipped.pr}, branch ${started.branch}, worktree ${started.worktree}. Everything it stacks on has merged.
- If the PR's base is not ${defaultBranch}, gh pr edit ${shipped.pr} --base ${defaultBranch}.
- If origin/${defaultBranch} has commits the branch lacks, git merge --no-edit origin/${defaultBranch} in the worktree. A conflict you can resolve without changing behavior, resolve and commit; otherwise git merge --abort and report conflict. Push, and wait for checks again (gh pr checks --watch); report red with failures if they fail.
- gh pr merge ${shipped.pr} --merge (a merge commit; never squash or rebase).
- bd close ${s.id}; git worktree remove ${started.worktree} (if it refuses over leftover files, leave the worktree and say so in failures; the merge still counts).`,
    `merge ${s.id}`,
    MERGED,
  );
  for (let round = 1; m && m.state === "red" && round <= MAX_RED_CI_ROUNDS; round++) {
    const fixed = await agent(
      `Repo: ${started.worktree} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(started.worktree, rel.config)}.
After merging ${defaultBranch} in, CI failed on PR ${shipped.pr}. Fix only what failed, as new commits, never rewriting history:
${m.failures}`,
      { label: `CI fix ${s.id} m${round}`, phase: "Ship", agentType: "dans-loop-implementer" },
    );
    if (!fixed) break;
    m = await ops(
      `In ${started.worktree}: git push, gh pr checks ${shipped.pr} --watch; if green, gh pr merge ${shipped.pr} --merge, then bd close ${s.id} and git worktree remove ${started.worktree}. Report red with failures otherwise.`,
      `merge ${s.id} ${round + 1}`,
      MERGED,
    );
  }
  if (!m || !m.merged) {
    await escalate(s, `merge stopped: ${m ? m.state : "agent died"}`, (m && m.failures) || "");
    return { ok: false };
  }
  return { ok: true };
};

// ---------- one unit (an epic, the contract or the phase test) ----------
const unitResults = {};
const runUnit = async (unit, stories) => {
  const loaded = await loadStories(unit, stories);
  if (!loaded) return { ok: false, reason: "loading stories failed" };
  const ids = Object.fromEntries(loaded.ids.map((x) => [x.key, x.id]));
  const out = [];
  let parentBranch = null;
  let parentMerged = Promise.resolve({ ok: true });
  let stopped = null;
  for (const st of stories) {
    const s = { ...st, id: ids[st.key] };
    if (stopped) {
      out.push({ id: s.id, outcome: `not started: stacks on ${stopped}` });
      continue;
    }
    const built = await buildStory(s, unit, parentBranch);
    if (built.fatal) {
      await parentMerged;
      return { ok: false, fatal: built.fatal, stories: out };
    }
    if (!built.ok) {
      stopped = s.id;
      out.push({ id: s.id, outcome: "escalated", reason: built.reason });
      continue;
    }
    const pushed = await pushStory(s, built, parentBranch);
    if (!pushed || !pushed.ok) {
      stopped = s.id;
      out.push({ id: s.id, outcome: "failed to push", reason: pushed && pushed.error });
      continue;
    }
    // The next story stacks on this branch now. In the background this one goes
    // to green, then merges once the story below it has.
    const below = parentMerged;
    const record = { id: s.id, pr: pushed.pr, review: built.result.outcome, designGaps: designGapsOf(built.result) };
    out.push(record);
    parentMerged = greenStory(s, built, pushed.pr).then((g) => {
      if (!g.ok) {
        stopped = stopped || s.id;
        record.outcome = `escalated: ${g.reason}`;
        return { ok: false };
      }
      return below.then((b) =>
        b.ok
          ? mergeStory(s, built, g).then((m) => {
              record.outcome = m.ok ? "merged" : "escalated at merge";
              return m;
            })
          : ((record.outcome = "not merged: the story below it stopped"), { ok: false }),
      );
    });
    parentBranch = built.started.branch;
  }
  const last = await parentMerged;
  return { ok: !stopped && last.ok, stories: out };
};

const epicPlanPrompt = (unit) => (findings) => `${house}
Plan epic ${unit.id} (lane ${unit.lane}) of phase ${N}. Everything it waits on has merged, so plan against the code on origin/${defaultBranch} as it is.
Read bd show ${unit.id}, the phase plan ${at(repo, rel.phasePlan)}, the design ${at(repo, rel.design)}, the breakdown's entry for this epic in ${at(repo, rel.breakdown)}, and docs/decisions/phase-${N}/.
Write ${at(repo, rel.epicPlan(unit.id))} (do not commit): the stories in stack order, each one reviewable PR in this lane's files only, with acceptance criteria a test can check and a review track. Light is for scaffolding, types, config and other changes with nothing worth a fight; anything with logic a reviewer should argue about is full.
${findings ? `Revise for these refute findings, and say in the file how each was handled:\n${JSON.stringify(findings, null, 2)}` : ""}`;

const done = {};
const runWhenReady = (unit) => {
  if (done[unit.id]) return done[unit.id];
  done[unit.id] = (async () => {
    try {
      return await runUnitWhenReady(unit);
    } catch (e) {
      return (unitResults[unit.id] = { ok: false, fatal: `${unit.id}: ${e && e.message ? e.message : e}` });
    }
  })();
  return done[unit.id];
};
const runUnitWhenReady = async (unit) => {
  {
    const deps = await Promise.all(
      unit.after.map((id) => {
        const u = units.find((x) => x.id === id);
        return u ? runWhenReady(u) : Promise.resolve({ ok: true });
      }),
    );
    const blockedBy = unit.after.filter((_, i) => !deps[i].ok);
    if (blockedBy.length) return (unitResults[unit.id] = { ok: false, reason: `waits on stopped ${blockedBy.join(", ")}` });
    let stories = unit.stories;
    if (!stories.length) {
      const planned = await planAndRefute({
        what: `epic ${unit.id}`,
        planPath: rel.epicPlan(unit.id),
        planPrompt: epicPlanPrompt(unit),
        schema: EPIC_PLAN,
        ph: "Epics",
      });
      if (!planned.ok) {
        if (planned.reason === "design change")
          await ops(
            `Send Dan a push notification (PushNotification via ToolSearch; skip if absent): "Calcify phase ${N}: epic ${unit.id} needs a design change before it can be planned." Then bd update ${unit.id} --append-notes with these findings and bd label add ${unit.id} human:\n${JSON.stringify(planned.designChanges, null, 2)}`,
            `design change ${unit.id}`,
            undefined,
            "Epics",
          );
        return (unitResults[unit.id] = { ok: false, ...planned });
      }
      stories = planned.plan.stories;
      await inMain(() =>
        ops(
          `Commit ${rel.epicPlan(unit.id)} alone to ${defaultBranch} (git pull --rebase first) and push.`,
          `commit ${unit.id} plan`,
          undefined,
          "Epics",
        ),
      );
    }
    log(`${unit.id}: ${stories.length} stories (${stories.filter((s) => s.track === "light").length} light)`);
    return (unitResults[unit.id] = await runUnit(unit, stories));
  }
};

phase("Stories");
await parallel(units.map((u) => () => runWhenReady(u)));

// A unit with no result or a fatal error means the workflow broke, not the work:
// stop here with the errors, and skip the gate so no report lands on main.
const fatal = units
  .filter((u) => !unitResults[u.id] || unitResults[u.id].fatal)
  .map((u) => (unitResults[u.id] ? unitResults[u.id].fatal : `${u.id}: no result`));
if (fatal.length) return { outcome: "failed", stage: "stories", errors: fatal, units: unitResults };

// ---------- gate ----------
phase("Gate");
const allOk = units.every((u) => unitResults[u.id] && unitResults[u.id].ok);
const gate = await inMain(() =>
  agent(
    `${house}
Phase gate for phase ${N}. ${allOk ? "Every unit merged." : "Some units stopped; this is a partial report, and the gate does not pass."}
1. git pull on ${defaultBranch} in ${repo}; uv sync --locked; run the phase test: ${phaseTestCommand}.${allOk ? "\n2. Run the Stalwart check the breakdown asks for at each phase gate (section 7, item 4), with whatever the repo provides for it; if nothing exists yet, say so in the report instead of improvising one." : ""}
3. Write ${rel.report}: what was built; how the modules are laid out now (a short tree with one line each); the decisions triage recorded (docs/decisions/phase-${N}/), each marked "decided by triage"; every escalation with its reason and bead; the design gaps reviewers noted; deferred-finding beads filed (bd list --label phase:${N} plus discovered-from); and the phase test and Stalwart results.
4. Commit the report alone to ${defaultBranch} and push.
5. For each child epic of ${phaseEpic} whose stories are all closed, bd close it. Leave ${phaseEpic} itself open: Dan closes it when he says go. Then bd dolt push.
Unit results:
${JSON.stringify(unitResults, null, 2)}
passed is true only when every unit merged and the phase test passed on ${defaultBranch}.`,
    { label: "phase gate", phase: "Gate", schema: GATE },
  ),
);

return {
  outcome: gate && gate.passed ? "phase gate passed: waiting for Dan" : "stopped: see report",
  gate,
  units: unitResults,
};
