export const meta = {
  name: "calcify-stories",
  description:
    "Take a short list of existing stories, one after another, through their review loop, a PR, green CI and merge; stop at the first one that fails",
  whenToUse:
    "A handful of ready beads that are not a whole phase, such as the front-end foundation. args: { repo, loopDir, stories: [{ id, track }] }. Safe to run beside a phase workflow: it never commits in the main checkout.",
  phases: [
    { title: "Preflight" },
    { title: "Stories", detail: "full or light track per story" },
    { title: "Ship", detail: "PR, CI to green, merge; CI fixes on opus", model: "sonnet" },
  ],
};

// args: { repo: "/home/dan/workspace/calcify",
//         loopDir: "/home/dan/.claude/skills/dans-implement-review-loop",
//         stories: [{ id: "calcify-abc.1", track: "full" | "light" }, ...],   in run order
//         decisionsDir?: folder from the repo root; each story gets <folder>/<story id>.md,
//           so two runs never write the same file. Prefer it to decisionsPath.
//         decisionsPath?: path from the repo root, one file for the whole list
//         settledPaths?: paths from the repo root, binding on every reviewer
//         taskNote?: text added to every story's task
//         label?: name used in notifications
//         defaultBranch?: "main", loopScripts?: where copies of the loop's scripts are }
// The stories are beads that already exist. Each starts from the latest default branch
// once the one before it has merged, so nothing is stacked.
// A phase workflow may be running in the main checkout at the same time: the only
// things done there are git fetch and adding or removing a worktree.
const missingArgs = ["repo", "loopDir", "stories"].filter(
  (k) => !args || args[k] === undefined || args[k] === "",
);
if (missingArgs.length)
  return {
    outcome: "failed",
    stage: "args",
    errors: [`missing args: ${missingArgs.join(", ")}; expected { repo, loopDir, stories }`],
  };
const { repo, loopDir, stories, defaultBranch = "main", label = "calcify stories" } = args;
if (!Array.isArray(stories) || !stories.length || stories.some((s) => !s || !s.id || !["full", "light"].includes(s.track)))
  return {
    outcome: "failed",
    stage: "args",
    errors: ['stories must be a list of { id, track } with track "full" or "light"'],
  };
const root = repo.replace(/\/$/, "");
const loopScripts = args.loopScripts || `${root}/.worktrees/.loop`;
const settledRel = args.settledPaths || [];
const decisionsDir = (args.decisionsDir || "").replace(/\/$/, "");
const decisionsOf = (id) => (decisionsDir ? `${decisionsDir}/${id}.md` : args.decisionsPath || "");
const taskNote = [
  args.taskNote || "",
  decisionsDir
    ? `Decisions other stories recorded are the other files in ${decisionsDir}/ (from the repo root). They bind this story too: read them before you decide anything they cover.`
    : "",
]
  .filter(Boolean)
  .join("\n\n");
const MAX_RED_CI_ROUNDS = 3;
// The base can move again while a conflict is being settled.
const MAX_CONFLICT_ROUNDS = 2;
const CI_FIX_MODEL = "opus";

const at = (base, p) => `${base.replace(/\/$/, "")}/${p}`;
const worktreeOf = (id) => at(root, `.worktrees/${id}`);
const configRel = ".claude/review-loop.md";

const house = `Repo: ${root} (main checkout). Work: ${label}.
Another workflow may be working in the main checkout right now. In ${root} itself you may only run git fetch, git worktree add, git worktree remove and bd commands: never commit, pull, merge, check out, stash or edit a file there. All other git work happens in the story's worktree.
Repo config: ${at(root, configRel)}: its commit format, trailers and never-commit list apply to every commit you make.
Run every bd command from ${root}. Never run bd dolt push. Never force-push, never rewrite pushed history, never push to ${defaultBranch}.`;

const ops = (prompt, lbl, schema, ph = "Ship") =>
  agent(`${house}\n${prompt}`, { label: lbl, phase: ph, model: "sonnet", schema });

const PREFLIGHT = {
  type: "object",
  properties: { ok: { type: "boolean" }, problems: { type: "array", items: { type: "string" } } },
  required: ["ok", "problems"],
};
const STARTED = {
  type: "object",
  properties: {
    ok: { type: "boolean" },
    closed: { type: "boolean", description: "true when the bead is already closed: an earlier run merged it" },
    worktree: { type: "string" },
    branch: { type: "string" },
    baseRef: { type: "string", description: "absolute sha the story's diff starts from" },
    task: { type: "string", description: "the task text built from the bead and its epic" },
    error: { type: "string" },
  },
  required: ["ok", "closed"],
};
const PUSHED = {
  type: "object",
  properties: { ok: { type: "boolean" }, pr: { type: "number" }, error: { type: "string" } },
  required: ["ok", "pr"],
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

// ---------- preflight ----------
phase("Preflight");
const pre = await ops(
  `Preflight. Read-only apart from git fetch origin:
- gh auth status works and can push to origin.
- The review loop's scripts ${loopScripts}/light.js and ${loopScripts}/workflow.js exist and are the same as ${loopDir}/light.js and ${loopDir}/workflow.js (cmp). If one is missing or differs, that is a problem: do not copy over them, another workflow may be using them.
- ${loopDir}/rubric.md exists.
- Each of these beads exists (bd show <id> --json): ${stories.map((s) => s.id).join(", ")}.
ok is true only when every check passes.`,
  "preflight",
  PREFLIGHT,
  "Preflight",
);
if (!pre) return { outcome: "failed", stage: "preflight" };
if (!pre.ok) return { outcome: "preflight failed", problems: pre.problems };

// ---------- one story ----------
const settled = (r) =>
  r && ["approved", "approved without final review", "settled by triage"].includes(r.outcome);

const escalate = (s, headline, detail) =>
  ops(
    `Story ${s.id} is escalated to Dan: ${headline}
bd update ${s.id} --append-notes "Workflow escalated: ${headline}"; bd label add ${s.id} human.
Then send Dan a push notification (find the PushNotification tool with ToolSearch; skip silently if there is none): "${label}: ${s.id} escalated: ${headline}".
Details for the notes, verbatim:
${detail}`,
    `escalate ${s.id}`,
  );

const deferredOf = (result) =>
  ((result && result.cycles) || [])
    .flatMap((c) =>
      c.review.findings.map((f) => ({ f, d: c.triage.decisions.find((x) => x.findingId === f.id) })),
    )
    .filter((x) => x.d && x.d.disposition === "defer")
    .map((x) => ({ title: x.f.title, refs: x.f.refs, observation: x.f.observation, risk: x.f.risk, reasoning: x.d.reasoning }));

const runStory = async (s) => {
  const started = await ops(
    `Start story ${s.id}.
- bd show ${s.id} --json. If it is closed, return ok true and closed true and do nothing else.
- bd update ${s.id} --claim (a claim an earlier run of this workflow left is yours; carry on).
- git fetch origin. If an earlier run left the worktree ${worktreeOf(s.id)}, reuse it with its branch and whatever is committed there. If only a branch claude/${s.id}-* exists, locally or on origin, add the worktree for that branch. Otherwise git worktree add ${worktreeOf(s.id)} -b claude/${s.id}-<short slug of the title> origin/${defaultBranch}.
- baseRef is git merge-base HEAD origin/${defaultBranch}, run in the worktree, as a full sha.
- task: the bead's title, description, acceptance criteria, design and notes, then the parent epic's title and description, as plain text.`,
    `start ${s.id}`,
    STARTED,
    "Stories",
  );
  if (!started || !started.ok) return { id: s.id, ok: false, outcome: "not started", reason: (started && started.error) || "the start agent died" };
  if (started.closed) return { id: s.id, ok: true, outcome: "merged in an earlier run" };
  if (!started.worktree || !started.branch || !started.baseRef || !started.task)
    return { id: s.id, ok: false, outcome: "not started", reason: "the start agent left out the worktree, branch, base or task" };

  const wt = started.worktree;
  const a = {
    repo: wt,
    baseRef: started.baseRef,
    defaultBranch,
    taskId: s.id,
    task: taskNote ? `${started.task}\n\n${taskNote}` : started.task,
    rubricPath: `${loopDir}/rubric.md`,
    configPath: at(wt, configRel),
    settledPaths: settledRel.map((p) => at(wt, p)),
    ...(decisionsOf(s.id) ? { decisionsPath: at(wt, decisionsOf(s.id)) } : {}),
  };
  let result;
  // A throw here is the workflow's own fault (unreadable script, syntax error), not the story's.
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
    return { id: s.id, ok: false, fatal: `${s.id}: review loop did not run: ${e && e.message ? e.message : e}` };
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
    return { id: s.id, ok: false, outcome: "escalated", reason: headline };
  }

  const deferred = deferredOf(result);
  const pushed = await ops(
    `Ship story ${s.id} from its worktree ${wt} (branch ${started.branch}).
- bd update ${s.id} --append-notes "Review: ${result.outcome}, ${(result.cycles || []).length} cycles."
${deferred.length ? `- File each deferred finding as a bead: bd create --type=task --priority=3 --deps discovered-from:${s.id} --title=<title> --description=<observation, risk, reasoning, refs>:\n${JSON.stringify(deferred, null, 2)}` : ""}
- git push -u origin ${started.branch}.
- If the branch already has an open PR (gh pr list --head ${started.branch}), use it. Otherwise gh pr create --base ${defaultBranch} --head ${started.branch}, titled with the story's title. Body: the bead id, the acceptance criteria and the review outcome. Then add marchese29 as assignee (gh pr edit --add-assignee).
Do not wait for checks. Return the PR number.`,
    `PR ${s.id}`,
    PUSHED,
  );
  if (!pushed || !pushed.ok) return { id: s.id, ok: false, outcome: "failed to push", reason: pushed && pushed.error };
  const pr = pushed.pr;

  const fix = (failures, lbl) =>
    agent(
      `Repo: ${wt} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(wt, configRel)}.
CI failed on PR ${pr}. Fix only what failed, as new commits (never amend or rebase: the branch is pushed), and re-run only the failing checks locally:
${failures}`,
      { label: lbl, phase: "Ship", model: CI_FIX_MODEL, agentType: "dans-loop-implementer" },
    );

  // GitHub runs no checks on a PR that conflicts with its base, which happens here when
  // another run merged into the default branch after this story branched.
  const check = (lbl) =>
    ops(
      `First make sure the checks can run: GitHub runs none on a PR that conflicts with its base.
- gh pr view ${pr} --json mergeable (ask again after a few seconds while it is UNKNOWN).
- If it is CONFLICTING: in ${wt}, git fetch origin and git merge --no-edit origin/${defaultBranch}. Resolve a conflict only where that changes no behavior: where both sides only added lines (a decisions file, imports, tests side by side), keep both sides' lines. Commit the merge in the repo config's commit format and git push origin ${started.branch}. Never rebase or amend: the branch is pushed. If a conflict needs more than that, git merge --abort and report conflict, with the files and the two sides in failures.
- Otherwise change nothing.
Then: Wait for the checks on PR ${pr} (story ${s.id}): gh pr checks ${pr} --watch. Report green, or red with the failing checks and the key log lines (gh run view --log-failed).`,
      lbl,
      CI,
    );
  // A conflict the first pass would not settle goes to a stronger agent before anyone is
  // asked. It stops only when the two sides cannot both hold. Returns null when it settled
  // the conflict, or the words to escalate with.
  const settle = async (failures, n, tag = "") => {
    if (n > MAX_CONFLICT_ROUNDS) return `PR ${pr} still conflicts with its base after ${MAX_CONFLICT_ROUNDS} merges`;
    const r = await agent(
      `Repo: ${wt} (branch ${started.branch}). Task id: ${s.id}. Repo config: ${at(wt, configRel)}.
PR ${pr} conflicts with ${defaultBranch}, and the first pass would not settle it:
${failures || "(it gave no detail)"}
- git fetch origin, then git merge --no-edit origin/${defaultBranch}.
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
    if (!r.resolved) return `PR ${pr} conflicts with ${defaultBranch} and the two sides cannot both hold: ${r.sides || r.summary}`;
    return null;
  };
  const conflictDetail = (failures) => failures || "No detail came back: read the PR's conflicts.";
  let ci = await check(`CI ${s.id}`);
  for (let n = 1; ci && ci.state === "conflict"; n++) {
    const stuck = await settle(ci.failures, n);
    if (stuck) {
      await escalate(s, stuck, conflictDetail(ci.failures));
      return { id: s.id, ok: false, pr, outcome: "escalated", reason: `merge conflict with ${defaultBranch}` };
    }
    ci = await check(`CI ${s.id} after conflict ${n}`);
  }
  for (let round = 1; ci && ci.state === "red"; round++) {
    if (round >= MAX_RED_CI_ROUNDS) {
      await escalate(s, `CI red after ${MAX_RED_CI_ROUNDS} rounds`, ci.failures || "");
      return { id: s.id, ok: false, pr, outcome: "escalated", reason: "CI red" };
    }
    const fixed = await fix(ci.failures, `CI fix ${s.id} ${round}`);
    if (!fixed) {
      await escalate(s, `the CI fix agent died on PR ${pr}`, ci.failures || "");
      return { id: s.id, ok: false, pr, outcome: "escalated", reason: "CI fix died" };
    }
    ci = await ops(
      `In ${wt}: git push origin ${started.branch}, then gh pr checks ${pr} --watch. Report green, or red with failing checks and key log lines.`,
      `CI ${s.id} ${round + 1}`,
      CI,
    );
  }
  if (!ci || ci.state !== "green") {
    await escalate(s, `CI check ${ci ? ci.state : "agent died"} on PR ${pr}`, (ci && ci.failures) || "");
    return {
      id: s.id,
      ok: false,
      pr,
      outcome: "escalated",
      reason: ci ? `the CI check reported ${ci.state}` : "the CI check agent died",
    };
  }

  const merge = (lbl) =>
    ops(
      `Merge story ${s.id}: PR ${pr}, branch ${started.branch}, worktree ${wt}.
- git fetch origin. If origin/${defaultBranch} has commits the branch lacks, git merge --no-edit origin/${defaultBranch} in the worktree. Resolve a conflict only where both sides only added lines (a decisions file, imports, tests side by side), keeping both sides' lines, and commit; otherwise git merge --abort and report conflict, with the files and the two sides in failures. Push, and wait for checks again (gh pr checks --watch); report red with failures if they fail.
- gh pr merge ${pr} --merge (a merge commit; never squash or rebase).
- bd close ${s.id} straight after the merge: a resumed run knows a merged story by its closed bead.
Do not remove the worktree: a later step does.`,
      lbl,
      MERGED,
    );
  let m = await merge(`merge ${s.id}`);
  for (let n = 1; m && m.state === "conflict"; n++) {
    const stuck = await settle(m.failures, n, "m");
    if (stuck) {
      await escalate(s, stuck, conflictDetail(m.failures));
      return { id: s.id, ok: false, pr, outcome: "escalated at merge", reason: `merge conflict with ${defaultBranch}` };
    }
    m = await merge(`merge ${s.id} after conflict ${n}`);
  }
  for (let round = 1; m && m.state === "red" && round <= MAX_RED_CI_ROUNDS; round++) {
    const fixed = await fix(m.failures, `CI fix ${s.id} m${round}`);
    if (!fixed) break;
    m = await ops(
      `In ${wt}: git push, gh pr checks ${pr} --watch; if green, gh pr merge ${pr} --merge, then bd close ${s.id}. Report red with failures otherwise. Do not remove the worktree.`,
      `merge ${s.id} ${round + 1}`,
      MERGED,
    );
  }
  if (!m || !m.merged) {
    await escalate(s, `merge stopped: ${m ? m.state : "agent died"}`, (m && m.failures) || "");
    return { id: s.id, ok: false, pr, outcome: "escalated at merge" };
  }
  // The merge already counts: a tidy that fails leaves a stray worktree, not an unmerged story.
  await ops(
    `Story ${s.id} merged as PR ${pr}. Tidy up: from ${root}, git worktree remove ${wt} (if it refuses over leftover files, leave the worktree and say so).`,
    `tidy ${s.id}`,
  );
  return { id: s.id, ok: true, pr, outcome: "merged", review: result.outcome, mergeSha: m.mergeSha };
};

// ---------- the list, in order ----------
phase("Stories");
const results = [];
let stopped = null;
for (const s of stories) {
  if (stopped) {
    results.push({ id: s.id, ok: false, outcome: `not started: ${stopped} stopped` });
    continue;
  }
  let r;
  try {
    r = await runStory(s);
  } catch (e) {
    r = { id: s.id, ok: false, fatal: `${s.id}: ${e && e.message ? e.message : e}` };
  }
  results.push(r);
  if (r.fatal) return { outcome: "failed", stage: "stories", errors: [r.fatal], stories: results };
  if (!r.ok) stopped = s.id;
  else log(`${s.id}: ${r.outcome}`);
}

return {
  outcome: stopped ? `stopped at ${stopped}` : "all stories merged",
  stories: results,
};
