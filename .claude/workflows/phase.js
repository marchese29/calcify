export const meta = {
  name: "calcify-phase",
  description:
    "Run one calcify phase: plan and refute, then plan each epic and take every story through its review track, stacked PR, green CI and merge; stop at the phase gate",
  whenToUse:
    "Dan says to start or resume a calcify phase. args: { phase, phaseEpic, repo, loopDir }. Run it with the main checkout on the default branch. A re-run picks up committed plans, existing beads, worktrees and PRs.",
  phases: [
    { title: "Preflight" },
    { title: "Phase plan", detail: "contract, phase test, epic order; refuted", model: "opus" },
    { title: "Epics", detail: "epic plan, refute, load stories", model: "opus" },
    { title: "Stories", detail: "full or light track per story" },
    { title: "Ship", detail: "stacked PR, CI to green, merge in order; CI fixes on opus", model: "sonnet" },
    { title: "Gate", detail: "phase test on main, report, stop for Dan" },
  ],
};

// args: { phase: 1, phaseEpic: "calcify-num", repo: "/home/dan/workspace/calcify",
//         loopDir: "/home/dan/.claude/skills/dans-implement-review-loop", defaultBranch?: "main",
//         loopScripts?: where preflight stages copies of loopDir's light.js and workflow.js }
// Nothing here touches the filesystem: every git, gh and bd step is an agent's.
// workflow() only loads a scriptPath inside the working directory, so the loop's
// scripts run from copies in the ignored .worktrees/.loop, which preflight refreshes.
// Every step is written to be re-run: a later run reads the committed plans and reuses
// the beads, worktrees, branches and PRs an earlier run left behind.
const missingArgs = ["phase", "phaseEpic", "repo", "loopDir"].filter(
  (k) => !args || args[k] === undefined || args[k] === "",
);
if (missingArgs.length)
  return {
    outcome: "failed",
    stage: "args",
    errors: [`missing args: ${missingArgs.join(", ")}; expected { phase, phaseEpic, repo, loopDir }`],
  };
const { phase: N, phaseEpic, repo, loopDir, defaultBranch = "main" } = args;
const loopScripts = args.loopScripts || `${repo.replace(/\/$/, "")}/.worktrees/.loop`;
const MAX_REFUTE_ROUNDS = 2;
// Planners, refuters and plan readers run on this model, for the phase and for each epic.
const PLAN_MODEL = "opus";
// The third red CI result on one story escalates it (breakdown 6.1, stage 5).
const MAX_RED_CI_ROUNDS = 3;
// The base can move again while a conflict is being settled.
const MAX_CONFLICT_ROUNDS = 2;
// CI fixes run as the loop's implementer, on this model instead of the implementer's own.
const CI_FIX_MODEL = "opus";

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
    existingPlans: {
      type: "array",
      items: { type: "string" },
      description: "file names already committed under the phase's plans folder on the default branch; empty on a first run",
    },
  },
  required: ["ok", "problems", "epics", "existingPlans"],
};
const DONE = {
  type: "object",
  properties: { ok: { type: "boolean" }, sha: { type: "string" }, error: { type: "string" } },
  required: ["ok"],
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
        properties: {
          key: { type: "string" },
          id: { type: "string" },
          closed: { type: "boolean", description: "true when the bead already existed and is closed" },
        },
        required: ["key", "id", "closed"],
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
    approvedAt: {
      type: "string",
      description: "the sha an earlier run's review passed at, only when that review still covers the branch",
    },
    error: { type: "string" },
  },
  required: ["ok", "worktree", "branch", "baseRef", "task"],
};
const CI = {
  type: "object",
  properties: {
    pr: { type: "number" },
    state: { type: "string", enum: ["green", "red", "conflict", "error"] },
    failures: {
      type: "string",
      description:
        "for red: the failing checks and the key lines of their logs; for conflict: the files and the two sides",
    },
  },
  required: ["pr", "state"],
};
const SETTLED = {
  type: "object",
  properties: {
    resolved: { type: "boolean" },
    files: { type: "array", items: { type: "string" } },
    summary: { type: "string", description: "what each resolved file now holds, in a line each" },
    sides: {
      type: "string",
      description:
        "when not resolved: the files, and what each side wants, for someone who has not seen the code",
    },
  },
  required: ["resolved", "summary"],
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
const planAndRefute = async ({ what, planPath, planPrompt, schema, ph, exists }) => {
  if (exists) {
    // Committed by an earlier run: it is settled, so read it back instead of planning again.
    const read = await agent(
      `${house}
The plan for ${what} is already committed at ${at(repo, planPath)} and is settled. Read it and return it as structured data, exactly as written: add, drop and reword nothing, and change no file.`,
      { label: `read ${what} plan`, phase: ph, model: PLAN_MODEL, schema },
    );
    return read ? { ok: true, plan: read, existing: true } : { ok: false, reason: `reading the ${what} plan failed` };
  }
  let plan = await agent(planPrompt(null), { label: `plan ${what}`, phase: ph, model: PLAN_MODEL, schema });
  if (!plan) return { ok: false, reason: `planning ${what} failed` };
  for (let round = 1; round <= MAX_REFUTE_ROUNDS; round++) {
    const refute = await agent(
      `${house}
You have no stake in this plan: attack it. Read ${at(repo, planPath)}, the design ${at(repo, rel.design)}, section 2 to 6 of ${at(repo, rel.breakdown)}, and the code on ${defaultBranch}.
Plan for ${what}, as structured data:
${JSON.stringify(plan, null, 2)}
Look for: anything that contradicts the design; a design section the plan should cover and doesn't; work that crosses lane boundaries (section 3); acceptance criteria no test can check; more than this step needs; stories that are not one reviewable PR each; a light track on a story that deserves full scrutiny. Read-only: change nothing.
Verdict "sound" if nothing is worth another round.`,
      { label: `refute ${what} ${round}`, phase: ph, model: PLAN_MODEL, schema: REFUTE },
    );
    if (!refute) return { ok: false, reason: `refuting ${what} failed` };
    const designChanges = refute.findings.filter((f) => f.designChange);
    if (designChanges.length)
      return { ok: false, reason: "design change", designChanges, plan };
    if (refute.verdict === "sound") break;
    const revised = await agent(planPrompt(refute.findings), {
      label: `revise ${what} ${round}`,
      phase: ph,
      model: PLAN_MODEL,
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
  `Preflight. Change nothing except what these steps name:
- bd dolt pull; git fetch origin.
- The main checkout is on ${defaultBranch} and clean. If it is behind origin/${defaultBranch}, git pull --ff-only: another run may have merged since it was last pulled. After that it is equal to origin/${defaultBranch}; check this last of all the steps here, and pull once more if a merge landed meanwhile.
- CI on origin/${defaultBranch} head is green (gh run list --branch ${defaultBranch} --limit 5).
- ${N > 1 ? `The report of phase ${N - 1}, docs/reports/phase-${N - 1}.md, exists on ${defaultBranch}.` : "No earlier phase report is needed for this phase."}
- gh auth status works and can push to origin.
- Stage the review loop's scripts: mkdir -p ${loopScripts}; cp ${loopDir}/light.js ${loopDir}/workflow.js ${loopScripts}/ (overwrite older copies). Both copies must exist afterwards, and ${loopDir}/rubric.md must exist.
List the child epics of ${phaseEpic} (bd show ${phaseEpic} --json, then each child) with their lane label.
existingPlans: the file names under docs/plans/phase-${N}/ on origin/${defaultBranch} (git ls-tree --name-only origin/${defaultBranch} docs/plans/phase-${N}/, base names only), or an empty list.
ok is true only when every check passes.`,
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
const existingPlans = pre.existingPlans || [];
const planExists = (path) => existingPlans.includes(path.split("/").pop());
const phasePlanned = await planAndRefute({
  what: `phase ${N}`,
  planPath: rel.phasePlan,
  planPrompt: phasePlanPrompt,
  schema: PHASE_PLAN,
  ph: "Phase plan",
  exists: planExists(rel.phasePlan),
});
if (!phasePlanned.ok) {
  if (phasePlanned.reason !== "design change") return { outcome: "failed", ...phasePlanned };
  await ops(
    `Send Dan a push notification (PushNotification via ToolSearch; skip if absent): "Calcify phase ${N}: the phase plan needs a design change before anything can be built." Then bd update ${phaseEpic} --append-notes with these findings and bd label add ${phaseEpic} human:\n${JSON.stringify(phasePlanned.designChanges, null, 2)}`,
    `design change phase ${N}`,
    undefined,
    "Phase plan",
  );
  return { outcome: "stopped: design change", ...phasePlanned };
}

// The run order comes from each unit's "after": an unknown id would be skipped silently
// and a cycle would never start, so both are caught before anything is committed.
const unitProblems = (us) => {
  const problems = [];
  const byId = new Map();
  for (const u of us) {
    if (byId.has(u.id)) problems.push(`unit ${u.id} is listed twice`);
    byId.set(u.id, u);
  }
  for (const u of us)
    for (const a of u.after)
      if (!byId.has(a)) problems.push(`unit ${u.id} waits on ${a}, which is not a unit id`);
  const state = {};
  const visit = (id, path) => {
    if (state[id] === "done" || !byId.has(id)) return;
    if (state[id] === "open") {
      problems.push(`units wait on each other in a cycle: ${[...path.slice(path.indexOf(id)), id].join(" -> ")}`);
      return;
    }
    state[id] = "open";
    for (const a of byId.get(id).after) visit(a, [...path, id]);
    state[id] = "done";
  };
  for (const u of us) visit(u.id, []);
  return problems;
};
let problems = unitProblems(phasePlanned.plan.units);
if (problems.length && !phasePlanned.existing) {
  const fixed = await agent(
    phasePlanPrompt(problems.map((p) => ({ title: "The units cannot be put in a run order", detail: p, designChange: false }))),
    { label: `revise phase ${N} order`, phase: "Phase plan", model: PLAN_MODEL, schema: PHASE_PLAN },
  );
  if (fixed) {
    phasePlanned.plan = fixed;
    problems = unitProblems(fixed.units);
  }
}
if (problems.length) return { outcome: "failed", stage: "phase plan", errors: problems };
const { units, phaseTestCommand } = phasePlanned.plan;

if (phasePlanned.existing) {
  log(`phase plan already committed: ${units.length} units`);
} else {
  const committed = await inMain(() =>
    ops(
      `Commit ${rel.phasePlan} alone to ${defaultBranch} (git pull --rebase first) and push. ok is true only when the commit is on origin/${defaultBranch}; return its sha.`,
      "commit phase plan",
      DONE,
      "Phase plan",
    ),
  );
  if (!committed || !committed.ok)
    return {
      outcome: "failed",
      stage: "commit phase plan",
      errors: [(committed && committed.error) || "the commit agent died"],
    };
  log(`phase plan committed: ${units.length} units`);
}

// ---------- loading stories ----------
const loadStories = (unit, stories) =>
  inMain(() =>
    ops(
      `Load these stories as beads under ${unit.parent}, in this order:
${JSON.stringify(stories, null, 2)}
An earlier run may have created some or all of them: list the children of ${unit.parent} first (bd list --parent ${unit.parent} --all --json). A child with the same title, or plainly the same story, is that story's bead: reuse it and create nothing for it.
For each story without a bead: bd create --type=task --parent=${unit.parent} --title=<title> --description=<description> --acceptance=<acceptance> --labels=phase:${N},lane:${unit.lane.toLowerCase()},review:<track>.
Then make each story block the next one (bd dep add <next> <previous>) where that link is missing, so bd ready gives the stack order. Then bd dolt push.
Return every story key with its bead id, and closed true for a bead that is already closed.`,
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
    // One decisions file per parent epic, as the repo config says; the phase-test
    // unit's stories sit under the phase epic.
    decisionsPath: at(wt, rel.decisions(unit.parent)),
    rubricPath: `${loopDir}/rubric.md`,
    configPath: at(wt, rel.config),
    // Units the phase plan broke into stories itself have no epic plan file.
    settledPaths: [
      at(wt, rel.design),
      at(wt, rel.phasePlan),
      ...(unit.hasEpicPlan ? [at(wt, rel.epicPlan(unit.id))] : []),
    ],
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

// A run that stops after a story's review passed leaves the story approved and unmerged.
// The next run takes it straight to its PR, unless the branch has changed since in a way
// no reviewer saw. A merge counts as unseen when someone changed its result by hand
// anywhere but the decisions files, where both sides only ever add lines.
const REVIEW_NOTE = "Review passed at";
const stillApproved = (dir) =>
  `- approvedAt: leave it out unless all of this holds, checked in the worktree. The bead's notes have a line "${REVIEW_NOTE} <sha>" (take the last one). That sha is an ancestor of HEAD (git merge-base --is-ancestor). Every commit after it is a merge (git rev-list --no-merges <sha>..HEAD prints nothing). And for each of those merges M, git merge-tree --write-tree M^1 M^2 prints a tree on its first line, even when it reports conflicts, and git diff --name-only <that tree> M names no file outside ${dir}/. Then approvedAt is that sha, in full.`;
const approvedEarlier = (s, started) => {
  log(`${s.id}: review passed in an earlier run at ${started.approvedAt.slice(0, 7)} and still covers the branch`);
  return { ok: true, started, result: { outcome: "approved in an earlier run", cycles: [], approvedEarlier: true } };
};

// Runs a story's review track in its worktree. Returns the loop result plus the start info.
const buildStory = async (s, unit, parentBranch) => {
  const started = await inMain(() =>
    ops(
      `Start story ${s.id}.
- bd show ${s.id} --json; stop with ok false and the reason in error if it is closed or blocked by anything other than ${parentBranch ? "the story it stacks on" : "nothing"}.
- bd update ${s.id} --claim (a claim an earlier run of this workflow left is yours; carry on).
- git fetch origin. If an earlier run left the worktree ${worktreeOf(s.id)}, reuse it with its branch and whatever is committed there. If only a branch claude/${s.id}-* exists, locally or on origin, add the worktree for that branch. Otherwise git worktree add ${worktreeOf(s.id)} -b claude/${s.id}-<short slug of the title> ${parentBranch ? `origin/${parentBranch}` : `origin/${defaultBranch}`}.
- baseRef is git merge-base HEAD ${parentBranch ? `origin/${parentBranch}` : `origin/${defaultBranch}`}, run in the worktree, as a full sha.
- task: the bead's title, description, acceptance criteria, design and notes, then the parent epic's title and description, as plain text.
${stillApproved(`docs/decisions/phase-${N}`)}`,
      `start ${s.id}`,
      STARTED,
      "Stories",
    ),
  );
  if (!started || !started.ok)
    return { ok: false, notStarted: true, reason: (started && started.error) || "the start agent died" };
  if (started.approvedAt) return approvedEarlier(s, started);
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
${result.approvedEarlier ? "" : `- bd update ${s.id} --append-notes "${REVIEW_NOTE} <the worktree's HEAD sha, in full>: ${result.outcome}, ${(result.cycles || []).length} cycles."`}
${deferred.length ? `- File each deferred finding as a bead: bd create --type=task --priority=3 --labels phase:${N} --deps discovered-from:${s.id} --title=<title> --description=<observation, risk, reasoning, refs>:\n${JSON.stringify(deferred, null, 2)}` : ""}
- git push -u origin ${started.branch}.
- If the branch already has an open PR (gh pr list --head ${started.branch}), use it. Otherwise gh pr create --base ${parentBranch || defaultBranch} --head ${started.branch}, titled with the story's title. Body: the bead id, the acceptance criteria, the review outcome, and "Stacked on ${parentBranch || defaultBranch}". Then add marchese29 as assignee (gh pr edit --add-assignee).
Do not wait for checks. Return the PR number.`,
    `PR ${s.id}`,
    PUSHED,
  );
};

// GitHub runs no checks on a PR that conflicts with its base. In a stack that happens
// when the story below took a rework or a merge of the default branch after this one
// branched, most often in the decisions file that every story of an epic adds lines to.
const level = (worktree, branch, pr) =>
  `First make sure the checks can run: GitHub runs none on a PR that conflicts with its base.
- gh pr view ${pr} --json baseRefName,mergeable (ask again after a few seconds while mergeable is UNKNOWN). If the base is not ${defaultBranch} and that branch's own PR has merged, gh pr edit ${pr} --base ${defaultBranch}, take ${defaultBranch} as the base and ask again.
- If mergeable is CONFLICTING: in ${worktree}, git fetch origin and git merge --no-edit origin/<the base>. Resolve a conflict only where that changes no behavior: where both sides only added lines (a decisions file, imports, tests side by side), keep both sides' lines. Commit the merge in the repo config's commit format and git push origin ${branch}. Never rebase or amend: the branch is pushed. If a conflict needs more than that, git merge --abort and report conflict, with the files and the two sides in failures.
- Otherwise change nothing.
Then: `;

// A conflict the first pass would not settle goes to a stronger agent before anyone is
// asked. It stops only when the two sides cannot both hold. Returns null when it settled
// the conflict, or the words to escalate with.
const settle = async (s, started, pr, failures, n, tag = "") => {
  if (n > MAX_CONFLICT_ROUNDS) return `PR ${pr} still conflicts with its base after ${MAX_CONFLICT_ROUNDS} merges`;
  const r = await agent(
    `Repo: ${started.worktree} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(started.worktree, rel.config)}.
PR ${pr} conflicts with its base, and the first pass would not settle it:
${failures || "(it gave no detail)"}
- gh pr view ${pr} --json baseRefName names the base. git fetch origin, then git merge --no-edit origin/<the base>.
- For each conflicted file, learn what each side was for before you touch it: git log --merge -p -- <file>, and the beads those commits name. Then write the version in which both sides' changes hold. Keep both where they are independent. Where they changed the same lines, write what does what both wanted.
- Run the repo config's scoped checks on the files you resolved, and fix what they find in those files. Change nothing else.
- Commit the merge in the repo config's commit format and git push origin ${started.branch}. Never rebase or amend: the branch is pushed.
- Only when the two sides want opposite behavior, so that no version does both: git merge --abort, change nothing, and report resolved false, with the files and what each side wants in sides.`,
    {
      label: `conflict ${s.id} ${tag}${n}`,
      phase: "Ship",
      model: CI_FIX_MODEL,
      agentType: "dans-loop-implementer",
      schema: SETTLED,
    },
  );
  if (!r) return `the conflict agent died on PR ${pr}`;
  if (!r.resolved) return `PR ${pr} conflicts with its base and the two sides cannot both hold`;
  return null;
};
const settleDetail = (failures) => failures || "No detail came back: read the PR's conflicts.";

// Take a pushed PR to green. Returns { ok, pr }.
const greenStory = async (s, built, pr) => {
  const { started } = built;
  const check = (label) =>
    ops(
      `${level(started.worktree, started.branch, pr)}Wait for the checks on PR ${pr} (story ${s.id}): gh pr checks ${pr} --watch. Report green, or red with the failing checks and the key log lines (gh run view --log-failed).`,
      label,
      CI,
    );
  let ci = await check(`CI ${s.id}`);
  for (let n = 1; ci && ci.state === "conflict"; n++) {
    const stuck = await settle(s, started, pr, ci.failures, n);
    if (stuck) {
      await escalate(s, stuck, settleDetail(ci.failures));
      return { ok: false, reason: "merge conflict with the base", pr };
    }
    ci = await check(`CI ${s.id} after conflict ${n}`);
  }
  for (let round = 1; ci && ci.state === "red"; round++) {
    if (round >= MAX_RED_CI_ROUNDS) {
      await escalate(s, `CI red after ${MAX_RED_CI_ROUNDS} rounds`, ci.failures || "");
      return { ok: false, reason: "CI red", pr: ci.pr };
    }
    const fixed = await agent(
      `Repo: ${started.worktree} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(started.worktree, rel.config)}.
CI failed on PR ${ci.pr}. Fix only what failed, as new commits (never amend or rebase: the branch is pushed), and re-run only the failing checks locally:
${ci.failures}`,
      { label: `CI fix ${s.id} ${round}`, phase: "Ship", model: CI_FIX_MODEL, agentType: "dans-loop-implementer" },
    );
    if (!fixed) {
      await escalate(s, `the CI fix agent died on PR ${ci.pr}`, ci.failures || "");
      return { ok: false, reason: "CI fix died", pr: ci.pr };
    }
    ci = await ops(
      `In ${started.worktree}: git push origin ${started.branch}, then gh pr checks ${ci.pr} --watch. Report green, or red with failing checks and key log lines.`,
      `CI ${s.id} ${round + 1}`,
      CI,
    );
  }
  if (!ci || ci.state !== "green") {
    await escalate(s, `CI check ${ci ? ci.state : "agent died"} on PR ${pr}`, (ci && ci.failures) || "");
    return { ok: false, reason: ci ? `the CI check reported ${ci.state}` : "the CI check agent died", pr };
  }
  return { ok: true, pr };
};

// Merge after the story below it merged. Returns { ok }.
const mergeStory = async (s, built, shipped) => {
  const { started } = built;
  const merge = (label) =>
    ops(
      `Merge story ${s.id}: PR ${shipped.pr}, branch ${started.branch}, worktree ${started.worktree}. Everything it stacks on has merged.
- If the PR's base is not ${defaultBranch}, gh pr edit ${shipped.pr} --base ${defaultBranch}.
- If origin/${defaultBranch} has commits the branch lacks, git merge --no-edit origin/${defaultBranch} in the worktree. Resolve a conflict only where both sides only added lines (a decisions file, imports, tests side by side), keeping both sides' lines, and commit; otherwise git merge --abort and report conflict, with the files and the two sides in failures. Push, and wait for checks again (gh pr checks --watch); report red with failures if they fail.
- gh pr merge ${shipped.pr} --merge (a merge commit; never squash or rebase).
- bd close ${s.id} straight after the merge: a resumed run knows a merged story by its closed bead.
Do not remove the worktree: a later step does.`,
      label,
      MERGED,
    );
  let m = await merge(`merge ${s.id}`);
  for (let n = 1; m && m.state === "conflict"; n++) {
    const stuck = await settle(s, started, shipped.pr, m.failures, n, "m");
    if (stuck) {
      await escalate(s, stuck, settleDetail(m.failures));
      return { ok: false };
    }
    m = await merge(`merge ${s.id} after conflict ${n}`);
  }
  for (let round = 1; m && m.state === "red" && round <= MAX_RED_CI_ROUNDS; round++) {
    const fixed = await agent(
      `Repo: ${started.worktree} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(started.worktree, rel.config)}.
After merging ${defaultBranch} in, CI failed on PR ${shipped.pr}. Fix only what failed, as new commits, never rewriting history:
${m.failures}`,
      { label: `CI fix ${s.id} m${round}`, phase: "Ship", model: CI_FIX_MODEL, agentType: "dans-loop-implementer" },
    );
    if (!fixed) break;
    m = await ops(
      `In ${started.worktree}: git push, gh pr checks ${shipped.pr} --watch; if green, gh pr merge ${shipped.pr} --merge, then bd close ${s.id}. Report red with failures otherwise. Do not remove the worktree.`,
      `merge ${s.id} ${round + 1}`,
      MERGED,
    );
  }
  if (!m || !m.merged) {
    await escalate(s, `merge stopped: ${m ? m.state : "agent died"}`, (m && m.failures) || "");
    return { ok: false };
  }
  // The worktree list belongs to the main checkout, so removing one takes its lock.
  // The merge already counts: a tidy that fails leaves a stray worktree, not an unmerged story.
  await inMain(() =>
    ops(
      `Story ${s.id} merged as PR ${shipped.pr}. Tidy up: git worktree remove ${started.worktree} (if it refuses over leftover files, leave the worktree and say so).`,
      `tidy ${s.id}`,
    ),
  );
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
  const unloaded = stories.filter((st) => !ids[st.key]).map((st) => st.key);
  if (unloaded.length) return { ok: false, reason: `no bead came back for stories ${unloaded.join(", ")}` };
  const closedKeys = new Set(loaded.ids.filter((x) => x.closed).map((x) => x.key));
  for (const st of stories) {
    const s = { ...st, id: ids[st.key] };
    if (closedKeys.has(st.key) && !parentBranch && !stopped) {
      // Merged and closed by an earlier run: the next story starts from the default branch.
      out.push({ id: s.id, outcome: "merged in an earlier run" });
      continue;
    }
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
      out.push({ id: s.id, outcome: built.notStarted ? "not started" : "escalated", reason: built.reason });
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
    parentMerged = greenStory(s, built, pushed.pr)
      .then((g) => {
        if (!g.ok) {
          stopped = stopped || s.id;
          record.outcome = `escalated: ${g.reason}`;
          return { ok: false };
        }
        return below.then((b) => {
          if (!b.ok) {
            record.outcome = "not merged: the story below it stopped";
            return { ok: false, fatal: b.fatal };
          }
          return mergeStory(s, built, g).then((m) => {
            record.outcome = m.ok ? "merged" : "escalated at merge";
            return m;
          });
        });
      })
      // This chain runs unawaited while the next story builds, so a throw must end
      // up in its result: a rejection nobody is listening for yet can kill the run.
      .catch((e) => {
        stopped = stopped || s.id;
        record.outcome = "workflow error";
        return { ok: false, fatal: `${s.id}: ${e && e.message ? e.message : e}` };
      });
    parentBranch = built.started.branch;
  }
  const last = await parentMerged;
  if (last.fatal) return { ok: false, fatal: last.fatal, stories: out };
  return { ok: !stopped && last.ok, stories: out };
};

const epicPlanPrompt = (unit) => (findings) => `${house}
Plan epic ${unit.id} (lane ${unit.lane}) of phase ${N}. Everything it waits on has merged and the main checkout was just pulled, so plan against the code there as it is.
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
      unit.hasEpicPlan = true;
      const exists = planExists(rel.epicPlan(unit.id));
      // The planner reads the main checkout, which merges on origin leave behind.
      const synced = await inMain(() =>
        ops(
          `In ${repo}: git pull --ff-only origin ${defaultBranch}. Change nothing else. ok is true when the checkout is at origin/${defaultBranch}.`,
          `sync main for ${unit.id}`,
          DONE,
          "Epics",
        ),
      );
      if (!synced || !synced.ok)
        return (unitResults[unit.id] = {
          ok: false,
          reason: `could not bring the main checkout up to date: ${(synced && synced.error) || "the agent died"}`,
        });
      const planned = await planAndRefute({
        what: `epic ${unit.id}`,
        planPath: rel.epicPlan(unit.id),
        planPrompt: epicPlanPrompt(unit),
        schema: EPIC_PLAN,
        ph: "Epics",
        exists,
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
      if (!stories.length) return (unitResults[unit.id] = { ok: false, reason: "the epic plan has no stories" });
      if (!planned.existing) {
        const committed = await inMain(() =>
          ops(
            `Commit ${rel.epicPlan(unit.id)} alone to ${defaultBranch} (git pull --rebase first) and push. ok is true only when the commit is on origin/${defaultBranch}; return its sha.`,
            `commit ${unit.id} plan`,
            DONE,
            "Epics",
          ),
        );
        // Story worktrees start from origin, so a plan that is not there binds nobody.
        if (!committed || !committed.ok)
          return (unitResults[unit.id] = {
            ok: false,
            reason: `committing the epic plan failed: ${(committed && committed.error) || "the agent died"}`,
          });
      }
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
1. git pull on ${defaultBranch} in ${repo}; uv sync --locked; run the phase test: ${phaseTestCommand}.
2. ${allOk ? "Run the Stalwart check the breakdown asks for at each phase gate (section 7, item 4), with whatever the repo provides for it; if nothing exists yet, say so in the report instead of improvising one." : "Skip the Stalwart check: the gate does not pass."}
3. Tidy the deferred-finding beads of this phase. Find them all: bd list --label phase:${N}, beads with a discovered-from link to ${phaseEpic} or anything under it, and open beads created during this phase that name one of its stories or files. For each one:
   - add the phase:${N} label if it is missing (bd label add <id> phase:${N});
   - add the discovered-from link to the story or epic it came from if it is missing (bd dep add <id> <source> --type discovered-from), only when the bead's text or a decisions file names that source; if nothing names it, leave the link off and say so in the report;
   - if a story merged later in this phase already did what the bead asks, check the code on ${defaultBranch} to confirm it, then bd close <id> --reason="Done by <story id>: <where in the code>". When in doubt, leave it open and say why in the report.
4. Write ${rel.report} (replace a report an earlier run left): what was built; how the modules are laid out now (a short tree with one line each); the decisions triage recorded (docs/decisions/phase-${N}/), each marked "decided by triage"; every escalation with its reason and bead; the design gaps reviewers noted; the deferred-finding beads from step 3, with what the tidy changed on each (label added, link added, closed as done, or left alone and why); and the phase test and Stalwart results.
5. Commit the report alone to ${defaultBranch} and push.
6. For each child epic of ${phaseEpic} whose stories are all closed, bd close it. Leave ${phaseEpic} itself open: Dan closes it when he says go. Then bd dolt push.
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
