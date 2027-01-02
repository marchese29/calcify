export const meta = {
  name: "calcify-frontend-phase",
  description:
    "Run one calcify front-end phase: check the server supports its boards, plan and refute, take every story through its loop (light, full, backend or frontend), stacked PR, green CI and merge, sweep the phase at the Duo sizes, and stop at the gate for Dan's look check",
  whenToUse:
    "Dan says to start or resume a calcify front-end phase. args: { phase, phaseEpic, repo, loopDir }. Run it with the main checkout on the default branch. A re-run picks up committed plans, existing beads, worktrees and PRs. While it runs, a question for Dan is written to <repo>/.worktrees/.answers/frontend-phase-<N>/<bead id>.question.md and waits 4 hours: write his answer to <bead id>.md beside it (first line STOP to leave it stopped) and the run carries on.",
  phases: [
    { title: "Preflight", detail: "checkout, CI, loop scripts, the config's Frontend section" },
    { title: "Phase plan", detail: "boards, server-support check, phase test in words by epic, epic order; refuted", model: "opus" },
    { title: "Epics", detail: "epic plan ending in one browser test story, refute, load stories tagged with loop, boards and sizes", model: "opus" },
    { title: "Stories", detail: "light, full, backend or frontend loop per story" },
    { title: "Ship", detail: "stacked PR, CI to green, merge in order; CI fixes on opus", model: "sonnet" },
    { title: "Duo sweep", detail: "the whole phase at the four Duo sizes; findings become stories, one round", model: "opus" },
    { title: "Gate", detail: "whole browser suite on main, screenshot packs in one place, report, stop for Dan" },
  ],
};

// args: { phase: 1, phaseEpic: "calcify-num", repo: "/home/dan/workspace/calcify",
//         loopDir: "/home/dan/.claude/skills/dans-implement-review-loop",
//         backendLoopDir?: the dans-backend-loop skill folder (default: loopDir's sibling),
//         frontendLoopDir?: the dans-frontend-loop skill folder (default: loopDir's sibling),
//         defaultBranch?: "main",
//         loopScripts?: where preflight stages copies of the four loop scripts,
//         shotsRoot?: where every screenshot of the phase is kept }
// The sibling of phase.js, for the web client (docs/design/2026-12-31-frontend-phase-workflow.md).
// Front-end phases are numbered on their own, so their plans, decisions, reports and
// labels are keyed "frontend-phase-N" and never meet the server's "phase-N".
// Nothing here touches the filesystem: every git, gh and bd step is an agent's.
// workflow() only loads a scriptPath inside the working directory, so the loops'
// scripts run from copies in the ignored .worktrees/.loop/frontend, which preflight refreshes.
// Where the style file, the boards copy and the browser test harness live is read from
// the repo config's Frontend section at run time; nothing about them is assumed here.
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
const { phase: N, phaseEpic, defaultBranch = "main" } = args;
const trim = (p) => p.replace(/\/$/, "");
const repo = trim(args.repo);
const loopDir = trim(args.loopDir);
const sibling = (name) => `${loopDir.split("/").slice(0, -1).join("/")}/${name}`;
const backendLoopDir = trim(args.backendLoopDir || sibling("dans-backend-loop"));
const frontendLoopDir = trim(args.frontendLoopDir || sibling("dans-frontend-loop"));
const loopScripts = trim(args.loopScripts || `${repo}/.worktrees/.loop/frontend`);
const KEY = `frontend-phase-${N}`;
const LABEL = `phase:frontend-${N}`;
// Screenshots stay out of git and out of every story's worktree, but survive a reboot:
// Dan's look check may come days after the run.
const shotsRoot = trim(args.shotsRoot || `${repo}/.worktrees/.shots/${KEY}`);
// A question for Dan waits this long for his answer, so one asked while he sleeps is
// still open in the morning. His answer is a file the session that started the run writes.
const ANSWER_HOURS = 4;
// How many times one story's loop is started again on Dan's answer.
const MAX_ANSWERS = 2;
const answersDir = trim(args.answersDir || `${repo}/.worktrees/.answers/${KEY}`);
const answerFile = (id) => `${answersDir}/${id}.md`;
const questionFile = (id) => `${answersDir}/${id}.question.md`;
const MAX_REFUTE_ROUNDS = 2;
// Planners, refuters, plan readers and the server-support check run on this model.
const PLAN_MODEL = "opus";
// The third red CI result on one story escalates it (breakdown 6.1, stage 5).
const MAX_RED_CI_ROUNDS = 3;
// The base can move again while a conflict is being settled.
const MAX_CONFLICT_ROUNDS = 2;
// CI fixes run as the loop's implementer, on this model instead of the implementer's own.
const CI_FIX_MODEL = "opus";
// Each loop's own models come from its script and its agents' definitions.
const LOOPS = ["light", "full", "backend", "frontend"];
const script = (loop) => `${loopScripts}/${loop}.js`;

// Screen sizes (workflow doc, section 5).
const IPHONE = { name: "iPhone", width: 393, height: 852 };
const DUO_SIZES = [
  { name: "Duo outer portrait", width: 466, height: 678 },
  { name: "Duo outer landscape", width: 678, height: 466 },
  { name: "Duo inner portrait", width: 626, height: 890 },
  { name: "Duo inner landscape", width: 890, height: 626 },
];
const sizeText = (s) => `${s.name} ${s.width}x${s.height}`;
const sizesOf = (s) => (s.loop === "frontend" ? [IPHONE, ...(s.duo ? DUO_SIZES : [])] : []);
const slug = (text) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

const rel = {
  config: ".claude/review-loop.md",
  design: "docs/design/2026-11-21-caldav-storage.md",
  workflowDoc: "docs/design/2026-12-31-frontend-phase-workflow.md",
  phasePlan: `docs/plans/${KEY}/README.md`,
  epicPlan: (id) => `docs/plans/${KEY}/${id}.md`,
  sweepPlan: `docs/plans/${KEY}/duo-sweep.md`,
  decisions: (id) => `docs/decisions/${KEY}/${id}.md`,
  report: `docs/reports/${KEY}.md`,
};
const at = (root, p) => `${trim(root)}/${p}`;
const worktreeOf = (id) => at(repo, `.worktrees/${id}`);
const storyShots = (id) => `${shotsRoot}/stories/${id}`;
const sweepShots = (size) => `${shotsRoot}/duo-sweep/${slug(size.name)}`;

const house = `Repo: ${repo} (main checkout, branch ${defaultBranch}). Calcify front-end phase ${N} (${KEY}), phase epic ${phaseEpic}.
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
    acceptance: { type: "string", description: "acceptance criteria, each checkable by a test or on the screen" },
    loop: {
      type: "string",
      enum: LOOPS,
      description:
        "light: config-like changes, one-liners and test-only PRs such as an epic's browser test. full: plumbing, scaffolding and test infrastructure. backend: server behaviour. frontend: screens and interactions",
    },
    boards: {
      type: "array",
      items: { type: "string" },
      description:
        "the wireframe boards the story builds or changes, named exactly as the phase plan names them; empty for a story that puts nothing on a screen",
    },
    duo: {
      type: "boolean",
      description:
        "true only for a frontend story one of whose boards has a layout of its own on the Duo; it is then checked at the four Duo sizes as well as the iPhone",
    },
    browserTest: {
      type: "boolean",
      description:
        "true only for the epic's browser test story: the one light-loop story, last in the stack, that writes the Playwright test for what the epic delivered",
    },
  },
  required: ["key", "title", "description", "acceptance", "loop", "boards", "duo", "browserTest"],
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
    frontend: {
      type: "object",
      description:
        "what the repo config says, copied from it and never guessed; an empty string for anything it does not say or that does not exist on the default branch",
      properties: {
        stylePath: { type: "string", description: "the style file, as a path from the repo root" },
        boardsPath: { type: "string", description: "the repo's copy of the wireframe boards, as a path from the repo root" },
        startServer: { type: "string", description: "the command that starts the server with seed data" },
        startApp: { type: "string", description: "the command that starts the app" },
        baseUrl: { type: "string" },
        browserTestCommand: { type: "string", description: "the command that runs the browser tests" },
        browserTestPath: { type: "string", description: "where browser tests live, as a path from the repo root" },
      },
      required: ["stylePath", "boardsPath", "startServer", "startApp", "baseUrl", "browserTestCommand", "browserTestPath"],
    },
  },
  required: ["ok", "problems", "epics", "existingPlans", "frontend"],
};
const DONE = {
  type: "object",
  properties: { ok: { type: "boolean" }, sha: { type: "string" }, error: { type: "string" } },
  required: ["ok"],
};
const BOARD = {
  type: "object",
  properties: {
    name: { type: "string", description: "the board's name, as the boards copy has it" },
    path: { type: "string", description: "where it is in the boards copy, as a path from the repo root" },
    shows: { type: "string", description: "one line: the screen or flow it shows" },
    duoLayout: { type: "boolean", description: "true when the board has a layout of its own on the Duo" },
  },
  required: ["name", "path", "shows", "duoLayout"],
};
const SERVER_SUPPORT = {
  type: "object",
  properties: {
    boards: { type: "array", items: BOARD, description: "every board this phase covers" },
    supported: { type: "boolean", description: "true only when the server on the default branch supplies everything these boards show and do" },
    missing: {
      type: "array",
      items: {
        type: "object",
        properties: {
          board: { type: "string", description: "the board, or the step of the walk when no board draws it" },
          need: { type: "string", description: "what the board shows or does that the server must supply" },
          detail: { type: "string", description: "what you looked for in the server's code and did not find, with paths" },
        },
        required: ["board", "need", "detail"],
      },
    },
  },
  required: ["boards", "supported", "missing"],
};
const PHASE_PLAN = {
  type: "object",
  properties: {
    boards: { type: "array", items: BOARD, description: "every board this phase covers" },
    units: {
      type: "array",
      description: "every epic of the phase, and nothing else; in a sensible start order",
      items: {
        type: "object",
        properties: {
          id: { type: "string", description: "the epic's bead id" },
          parent: { type: "string", description: "bead the epic's stories go under: the epic itself" },
          lane: { type: "string", description: "the epic's lane label" },
          after: {
            type: "array",
            items: { type: "string" },
            description: "unit ids that must be fully merged first, including the previous unit in the same lane",
          },
          testSteps: {
            type: "string",
            description:
              "this epic's part of the phase test in words: what a person does in the browser, step by step, and what they see after each step, once this epic and everything it waits on has merged",
          },
        },
        required: ["id", "parent", "lane", "after", "testSteps"],
      },
    },
  },
  required: ["boards", "units"],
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
          serverGap: {
            type: "boolean",
            description: "true only when a board needs something the server on the default branch does not do",
          },
        },
        required: ["title", "detail", "designChange", "serverGap"],
      },
    },
    questions: {
      type: "array",
      description:
        "choices only Dan can make; empty is normal. Not for anything the planner can fix or the design, boards, style file or decisions files already settle",
      items: {
        type: "object",
        properties: {
          question: { type: "string", description: "in plain product terms, for someone who has not read the code" },
          why: { type: "string", description: "which stories would have to guess, and what a wrong guess costs" },
          options: { type: "array", items: { type: "string" } },
          recommendation: { type: "string", description: "the option to take if Dan does not answer, and why" },
        },
        required: ["question", "why", "options", "recommendation"],
      },
    },
  },
  required: ["verdict", "findings", "questions"],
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
const PUSHED = {
  type: "object",
  properties: { ok: { type: "boolean" }, pr: { type: "number" }, error: { type: "string" } },
  required: ["ok", "pr"],
};
const SWEEP_REVIEW = {
  type: "object",
  properties: {
    summary: { type: "string", description: "what you drove at your size, which server you ran against, and what you could not reach" },
    blocked: {
      type: "string",
      description: "set only when you could not run the app at all; say what you tried and what failed",
    },
    findings: {
      type: "array",
      items: {
        type: "object",
        properties: {
          title: { type: "string" },
          board: { type: "string", description: "the board of the screen it shows on" },
          screen: { type: "string", description: "the screen and the step where it shows" },
          observation: { type: "string", description: "what you saw, and why it looks dumb at this size" },
          screenshots: { type: "array", items: { type: "string" }, description: "absolute paths" },
          refs: { type: "string", description: "file:line, when tracing it was cheap; otherwise empty" },
        },
        required: ["title", "board", "screen", "observation", "screenshots", "refs"],
      },
    },
    screenshots: {
      type: "array",
      description: "every screenshot you kept, including those of screens that are fine",
      items: {
        type: "object",
        properties: { path: { type: "string" }, shows: { type: "string" } },
        required: ["path", "shows"],
      },
    },
  },
  required: ["summary", "findings", "screenshots"],
};
const SWEEP_PLAN = {
  type: "object",
  properties: {
    stories: { type: "array", items: STORY, description: "in stack order; each one PR; light or frontend only; empty when nothing is worth a story" },
    notes: {
      type: "array",
      items: { type: "string" },
      description: "findings that became no story, each with why: for Dan to read",
    },
  },
  required: ["stories", "notes"],
};
const GATE = {
  type: "object",
  properties: {
    passed: { type: "boolean", description: "the machine check only" },
    reportPath: { type: "string" },
    screenshotsIndex: { type: "string", description: "absolute path of the index of every screenshot pack" },
    summary: { type: "string" },
  },
  required: ["passed", "reportPath", "screenshotsIndex", "summary"],
};

// ---------- stopping for Dan ----------
// A plan that cannot stand is never committed. The file the planner wrote is removed,
// so the main checkout is clean for the next run; the findings go on the bead.
const stopForDan = (beadId, message, findings, planPath, ph) =>
  inMain(() =>
    ops(
      `Send Dan a push notification (PushNotification via ToolSearch; skip if absent): "Calcify ${KEY}: ${message}" Then bd update ${beadId} --append-notes with these findings and bd label add ${beadId} human:
${JSON.stringify(findings, null, 2)}
${planPath ? `Then, only if ${at(repo, planPath)} is not tracked by git (git ls-files --error-unmatch fails), delete it: it is this run's uncommitted draft.` : ""}`,
      `stop for Dan: ${beadId}`,
      undefined,
      ph,
    ),
  );

// ---------- asking Dan while the run goes on ----------
// Never inside inMain: it would hold the main checkout for hours.
const ANSWER = {
  type: "object",
  properties: {
    answered: { type: "boolean", description: "true only when the answer file appeared before the deadline" },
    stop: { type: "boolean", description: "true when the answer's first line is STOP" },
    answer: { type: "string", description: "the answer file's text, verbatim; empty when there was none" },
  },
  required: ["answered", "stop", "answer"],
};
const askDan = (beadId, headline, body, ph) =>
  agent(
    `${house}
Dan is asked something about ${beadId}, and the run waits up to ${ANSWER_HOURS} hours for his answer. Do these in order.
1. mkdir -p ${answersDir}. If ${answerFile(beadId)} exists, it is left from an earlier question: mv it to ${answerFile(beadId)}.old-$(date +%s). Write ${questionFile(beadId)} with the headline and the details below, verbatim.
2. bd update ${beadId} --append-notes "Front-end phase workflow asks Dan: ${headline}. Full text: ${questionFile(beadId)}"; bd label add ${beadId} human.
3. Send Dan a push notification (find the PushNotification tool with ToolSearch; skip silently if there is none): "Calcify ${KEY}: ${beadId} needs your answer: ${headline}. Answer within ${ANSWER_HOURS}h and the run carries on."
4. Write the deadline once: echo $(( $(date +%s) + ${ANSWER_HOURS * 3600} )) > ${answerFile(beadId)}.deadline
5. Wait. Run exactly this command, with the Bash tool's timeout set to 600000, and run it again each time it prints WAITING. Do nothing else between runs, and do not give up early: it can take ${ANSWER_HOURS * 7} runs.
end=$(cat ${answerFile(beadId)}.deadline); n=0; while [ ! -s ${answerFile(beadId)} ] && [ $(date +%s) -lt $end ] && [ $n -lt 55 ]; do sleep 10; n=$((n+1)); done; if [ -s ${answerFile(beadId)} ]; then echo ANSWERED; elif [ $(date +%s) -ge $end ]; then echo TIMEOUT; else echo WAITING; fi
6. rm ${answerFile(beadId)}.deadline.
   On ANSWERED: read ${answerFile(beadId)}; bd update ${beadId} --append-notes "Dan answered: <the text>"; unless its first line is STOP, bd label remove ${beadId} human; then mv ${answerFile(beadId)} ${answerFile(beadId)}.answered-$(date +%s). Return the text as answer.
   On TIMEOUT: bd update ${beadId} --append-notes "Dan did not answer within ${ANSWER_HOURS} hours." Leave the human label.
You never answer for Dan, and never write the answer file yourself.
Headline: ${headline}
Details:
${body}`,
    { label: `ask Dan: ${beadId}`, phase: ph, model: "sonnet", effort: "low", schema: ANSWER },
  );

// ---------- plan + refute, shared by the phase and each epic ----------
const planAndRefute = async ({ what, planPath, planPrompt, schema, ph, exists, askBead }) => {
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
  const questions = [];
  for (let round = 1; round <= MAX_REFUTE_ROUNDS; round++) {
    const refute = await agent(
      `${house}
You have no stake in this plan: attack it. Read ${at(repo, planPath)}, the design ${at(repo, rel.design)}, sections 3 to 6 of ${at(repo, rel.workflowDoc)}, the boards under ${at(repo, fe.boardsPath)}, the style file ${at(repo, fe.stylePath)}, and the code on ${defaultBranch}.
Plan for ${what}, as structured data:
${JSON.stringify(plan, null, 2)}
Look for:
- anything that contradicts the design, or a board of this phase the plan should cover and doesn't;
- something a board shows or does that the server on ${defaultBranch} cannot supply: check the server's code, not only the design, and mark it serverGap;
- acceptance criteria that neither a test nor a look at the screen can check;
- more than this step needs; stories that are not one reviewable PR each;
- a story in the wrong loop (workflow doc, section 4): a light story that deserves full scrutiny; a frontend story that would have to change the server, or that is asked to write browser tests; a screen or interaction in any loop but frontend; server behaviour in any loop but backend;
- wrong boards or sizes on a story (section 5): a frontend story with no board; duo true on a story whose boards have no layout of their own on the Duo, or false on one whose boards do;
- a phase test whose steps wait on a timer instead of on what the screen shows; in a phase plan, an epic with no part of the phase test, or a part that needs screens a later epic builds;
- in an epic plan, the browser test story (browserTest true): there is exactly one, it is last in the stack and in the light loop, and its acceptance criteria cover every step of this epic's part of the phase test as the phase plan words it, and nothing a later epic builds. A missing step is a finding.
Separately from the findings, list questions for Dan: a choice about what a person sees or can do that the design, the boards, the style file and docs/decisions/ leave open, and that a story of this plan would otherwise have to guess at or stop and ask him about halfway through building. He is asked once, now, before any of these stories starts. Plain taste that is cheap to change later is not a question; nor is anything the planner can settle by reading. ${questions.length ? `Already on the list, do not repeat: ${JSON.stringify(questions.map((q) => q.question))}.` : ""} An empty list is normal.
Read-only: change nothing.
Verdict "sound" if nothing is worth another round.`,
      { label: `refute ${what} ${round}`, phase: ph, model: PLAN_MODEL, schema: REFUTE },
    );
    if (!refute) return { ok: false, reason: `refuting ${what} failed` };
    questions.push(...(refute.questions || []));
    const designChanges = refute.findings.filter((f) => f.designChange);
    const serverGaps = refute.findings.filter((f) => f.serverGap && !f.designChange);
    if (designChanges.length) return { ok: false, reason: "design change", stoppers: designChanges, plan };
    if (serverGaps.length) return { ok: false, reason: "server gap", stoppers: serverGaps, plan };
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
  // All of a plan's questions go to Dan in one batch, before any of its stories starts.
  // With no answer the plan takes each recommendation and says so, for him to overrule.
  if (questions.length && askBead) {
    log(`${what}: ${questions.length} question(s) for Dan before its stories start`);
    const asked = await askDan(
      askBead,
      `${questions.length} question(s) before ${what} is built`,
      questions
        .map(
          (q, i) =>
            `${i + 1}. ${q.question}\n   Why it matters: ${q.why}\n   Options: ${q.options.join(" | ")}\n   Taken if you do not answer: ${q.recommendation}`,
        )
        .join("\n"),
      ph,
    );
    if (asked && asked.answered && asked.stop)
      return { ok: false, reason: `Dan stopped ${what} at its questions: ${asked.answer}` };
    const settledBy =
      asked && asked.answered
        ? {
            title: "Dan answered the plan's questions: his answers bind",
            detail: `Questions:\n${JSON.stringify(questions, null, 2)}\nDan's answers, verbatim:\n${asked.answer}\nWrite each question and his answer into the plan file under a heading "Answered by Dan", and change the stories to fit.`,
          }
        : {
            title: `Dan did not answer the plan's questions within ${ANSWER_HOURS} hours: take each recommendation`,
            detail: `Questions:\n${JSON.stringify(questions, null, 2)}\nWrite each question and the recommendation taken into the plan file under a heading "Assumed without Dan", and change the stories to fit.`,
          };
    const revised = await agent(planPrompt([{ ...settledBy, designChange: false, serverGap: false }]), {
      label: `settle ${what} questions`,
      phase: ph,
      model: PLAN_MODEL,
      schema,
    });
    if (!revised) return { ok: false, reason: `writing Dan's answers into ${what} failed` };
    plan = revised;
  }
  return { ok: true, plan };
};
const stopMessage = (reason, what) =>
  reason === "design change"
    ? `${what} needs a design change before anything can be built.`
    : `${what} needs something the server does not do yet.`;

// ---------- preflight ----------
phase("Preflight");
const pre = await ops(
  `Preflight. Change nothing except what these steps name:
- bd dolt pull; git fetch origin.
- The main checkout is on ${defaultBranch} and clean. If it is behind origin/${defaultBranch}, git pull --ff-only: another run may have merged since it was last pulled. After that it is equal to origin/${defaultBranch}; check this last of all the steps here, and pull once more if a merge landed meanwhile.
- CI on origin/${defaultBranch} head is green (gh run list --branch ${defaultBranch} --limit 5).
- ${N > 1 ? `The report of the phase before this one exists on ${defaultBranch}: docs/reports/frontend-phase-${N - 1}.md, or docs/reports/phase-${N - 1}.md when that phase was a server phase. Phases share one numbering, so the first front-end phase follows a server phase.` : "No earlier phase report is needed for this phase."}
- gh auth status works and can push to origin.
- Stage the loops' scripts: mkdir -p ${loopScripts}; then copy, overwriting older copies:
  cp ${loopDir}/light.js ${script("light")}
  cp ${loopDir}/workflow.js ${script("full")}
  cp ${backendLoopDir}/workflow.js ${script("backend")}
  cp ${frontendLoopDir}/workflow.js ${script("frontend")}
  All four copies must exist afterwards, and so must the rubrics ${loopDir}/rubric.md, ${backendLoopDir}/test-rubric.md and ${frontendLoopDir}/frontend-rubric.md.
- mkdir -p ${shotsRoot}. git check-ignore must say it is ignored, or it must be outside ${repo}.
- The front-end foundation is in place. Read ${at(repo, rel.config)} and fill in "frontend" from it, copying what it says and guessing nothing. A thing the config does not say is an empty string and a problem that names the missing line, for example: "${rel.config} has no Frontend section" or "the Frontend section of ${rel.config} names no style file". Needed:
  - a Frontend section;
  - the style file, and the file exists on ${defaultBranch};
  - where the repo's copy of the wireframe boards is, and it exists on ${defaultBranch} with at least one board in it;
  - the command that starts the server with seed data (and a fixed "today", if the config gives a way), the command that starts the app, and the base URL;
  - the browser test harness: the command that runs the browser tests and where they live, and that place exists on ${defaultBranch}.
List the child epics of ${phaseEpic} (bd show ${phaseEpic} --json, then each child) with their lane label.
existingPlans: the file names under docs/plans/${KEY}/ on origin/${defaultBranch} (git ls-tree --name-only origin/${defaultBranch} docs/plans/${KEY}/, base names only), or an empty list.
ok is true only when every check passes.`,
  "preflight",
  PREFLIGHT,
  "Preflight",
);
if (!pre) return { outcome: "failed", stage: "preflight" };
const fe = pre.frontend || {};
// The script's own check, in case the agent said ok with a hole in what it read.
const feNeeds = {
  stylePath: "the style file",
  boardsPath: "where the copy of the wireframe boards is",
  startServer: "the command that starts the server with seed data",
  startApp: "the command that starts the app",
  baseUrl: "the base URL",
  browserTestCommand: "the command that runs the browser tests",
  browserTestPath: "where the browser tests live",
};
const feMissing = Object.keys(feNeeds)
  .filter((k) => !fe[k] || !String(fe[k]).trim())
  .map((k) => `${rel.config} does not give ${feNeeds[k]} (Frontend section), or it is not on ${defaultBranch}: the front-end foundation lane has to land first`);
if (!pre.ok || feMissing.length)
  return { outcome: "preflight failed", problems: [...new Set([...(pre.problems || []), ...feMissing])] };

const frontendNote = `Front end: the style file is ${fe.stylePath}, the boards are under ${fe.boardsPath}, and browser tests live under ${fe.browserTestPath} and run with: ${fe.browserTestCommand}. The Frontend section of the repo config says how to start the server with seed data and the app.`;

// ---------- boards and the server-support check ----------
phase("Phase plan");
// Runs on every run, before any plan is written or story started: nothing is built
// on a server that cannot feed the boards.
const support = await agent(
  `${house}
${frontendNote}
Server-support check for front-end phase ${N}. Read-only: change nothing.
1. Work out which wireframe boards this phase covers: read the boards under ${at(repo, fe.boardsPath)}, section 2 of ${at(repo, rel.workflowDoc)}, the phase epic (bd show ${phaseEpic}) and its epics:
${JSON.stringify(pre.epics, null, 2)}
${(pre.existingPlans || []).includes("README.md") ? `The phase plan is already committed at ${at(repo, rel.phasePlan)}: use exactly the boards it lists.` : ""}
For each board say whether it has a layout of its own on the Duo (workflow doc, section 5).
2. For every board, list each thing it shows or does that the server must supply: a value on the screen, a list and its order or grouping, an action, a live update, an error the screen tells apart.
3. Boards do not draw everything. Walk the phase as a person would, from signed out to the last thing the phase delivers${(pre.existingPlans || []).includes("README.md") ? `, following the phase test in ${at(repo, rel.phasePlan)} step by step` : ", following the epics' goals"}, and add what the server must supply between the boards: where a member lands after signing in from an address other than the first page, what a reload or a deep address shows, what a second member sees when the first changes something, what happens when the session ends or the connection drops. Mark each of these with the step it comes from, not a board.
4. For each of those, find it in the server's code on ${defaultBranch} (routes, response fields, events), and in the design ${at(repo, rel.design)}. Something the design promises and the code does not do is missing. Something the design says the client does on its own is not the server's to supply. Something one of this phase's epics above says it builds on the server is not missing either: that epic closes the gap inside the phase, and the epics that need it wait on it. Leave those out of missing.
supported is true only when nothing is missing.`,
  { label: "server-support check", phase: "Phase plan", model: PLAN_MODEL, schema: SERVER_SUPPORT },
);
if (!support) return { outcome: "failed", stage: "server-support check" };
if (!support.supported || support.missing.length) {
  await stopForDan(
    phaseEpic,
    "the server does not yet support everything this phase's boards show. No story was started.",
    support.missing,
    null,
    "Phase plan",
  );
  return { outcome: "stopped: server support missing", boards: support.boards, missing: support.missing };
}
if (!support.boards.length)
  return { outcome: "failed", stage: "server-support check", errors: ["no wireframe board was found for this phase"] };

// ---------- phase plan ----------
const phasePlanPrompt = (findings) => `${house}
${frontendNote}
You plan front-end phase ${N} at the phase level only. Read the design ${at(repo, rel.design)}, the workflow doc ${at(repo, rel.workflowDoc)} (sections 2 to 6), the style file, and these epics:
${JSON.stringify(pre.epics, null, 2)}
The boards this phase covers, which the server was just checked against. Plan for exactly these; if one is missing or does not belong, say so in the plan file and leave the list as it is:
${JSON.stringify(support.boards, null, 2)}
Write ${at(repo, rel.phasePlan)} (create the folder; do not commit) with:
- what the phase delivers;
- the boards it covers, each with its path and whether it has a layout of its own on the Duo;
- the phase test in words, split by epic: under each epic, what a person does in the browser, step by step, and what they see after each step, using only what that epic and the epics it waits on deliver. Read in run order, the parts walk the whole phase. Every part runs against a real server with seed data, and every step waits on what the screen shows, never on a timer or a sleep. Each epic's part goes in its unit's testSteps, word for word as in the file;
- each epic's lane and what it waits on, with a line on why.
Every epic has a part of the phase test, however small: the last story of each epic's plan writes that part as a Playwright browser test, so there is one browser test per epic and no test for the phase as a whole.
Do not break epics into stories: each epic plans itself later. The units are the epics and nothing else; each unit's parent is the epic itself.
${findings ? `Revise your plan file and output for these refute findings, and say in the file how each was handled:\n${JSON.stringify(findings, null, 2)}` : ""}`;
const existingPlans = pre.existingPlans || [];
const planExists = (path) => existingPlans.includes(path.split("/").pop());
const phasePlanned = await planAndRefute({
  what: `front-end phase ${N}`,
  planPath: rel.phasePlan,
  planPrompt: phasePlanPrompt,
  schema: PHASE_PLAN,
  ph: "Phase plan",
  exists: planExists(rel.phasePlan),
  askBead: phaseEpic,
});
if (!phasePlanned.ok) {
  if (!phasePlanned.stoppers) return { outcome: "failed", ...phasePlanned };
  await stopForDan(
    phaseEpic,
    stopMessage(phasePlanned.reason, "the phase plan"),
    phasePlanned.stoppers,
    rel.phasePlan,
    "Phase plan",
  );
  return { outcome: `stopped: ${phasePlanned.reason}`, ...phasePlanned };
}

// Each epic's last story writes that epic's part of the phase test as a browser test,
// so an epic with no part has nothing to write: that is caught here too.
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
    if (!(u.testSteps || "").trim()) problems.push(`unit ${u.id} has no part of the phase test (testSteps is empty)`);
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
    phasePlanPrompt(
      problems.map((p) => ({ title: "The units cannot be run as planned", detail: p, designChange: false, serverGap: false })),
    ),
    { label: `revise ${KEY} order`, phase: "Phase plan", model: PLAN_MODEL, schema: PHASE_PLAN },
  );
  if (fixed) {
    phasePlanned.plan = fixed;
    problems = unitProblems(fixed.units);
  }
}
if (problems.length) return { outcome: "failed", stage: "phase plan", errors: problems };
const { units } = phasePlanned.plan;
// The phase test in words is the epics' parts, in the plan's order.
const phaseTestSteps = units.map((u) => `Epic ${u.id} (${u.lane}):\n${u.testSteps}`).join("\n\n");
const phaseBoards = phasePlanned.plan.boards;

if (phasePlanned.existing) {
  log(`phase plan already committed: ${units.length} units, ${phaseBoards.length} boards`);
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
  log(`phase plan committed: ${units.length} units, ${phaseBoards.length} boards`);
}

// ---------- a story's tags ----------
// Boards as the frontend loop wants them: text that names each board and where it is.
const boardsText = (s, root) =>
  (s.boards || [])
    .map((name) => {
      const b = phaseBoards.find((x) => x.name === name);
      return b ? `${b.name} (${at(root, b.path)}): ${b.shows}` : `${name} (under ${at(root, fe.boardsPath)})`;
    })
    .join("; ");
const tagsText = (s, root) =>
  [
    `Loop: ${s.loop}.`,
    (s.boards || []).length ? `Boards: ${boardsText(s, root)}.` : "Boards: none.",
    sizesOf(s).length ? `Screen sizes: ${sizesOf(s).map(sizeText).join(", ")}.` : "",
  ]
    .filter(Boolean)
    .join("\n");
const loopMix = (stories) =>
  LOOPS.map((l) => [l, stories.filter((s) => s.loop === l).length])
    .filter(([, n]) => n)
    .map(([l, n]) => `${n} ${l}`)
    .join(", ");

// ---------- loading stories ----------
const loadStories = (unit, stories, ph = "Epics") =>
  inMain(() =>
    ops(
      `Load these stories as beads under ${unit.parent}, in this order. Each has a "tags" text: its loop, boards and screen sizes.
${JSON.stringify(
  stories.map((s) => ({
    key: s.key,
    title: s.title,
    description: s.description,
    acceptance: s.acceptance,
    tags: tagsText(s, "."),
    labels: [LABEL, `lane:${slug(unit.lane)}`, `loop:${s.loop}`, ...(sizesOf(s).length ? [`sizes:${s.duo ? "iphone-duo" : "iphone"}`] : [])].join(","),
  })),
  null,
  2,
)}
An earlier run may have created some or all of them: list the children of ${unit.parent} first (bd list --parent ${unit.parent} --all --json). A child with the same title, or plainly the same story, is that story's bead: reuse it and create nothing for it.
For each story without a bead: bd create --type=task --parent=${unit.parent} --title=<title> --description=<description, then a blank line, then the tags text> --acceptance=<acceptance> --labels=<labels>.
Then make each story block the next one (bd dep add <next> <previous>) where that link is missing, so bd ready gives the stack order. Then bd dolt push.
Return every story key with its bead id, and closed true for a bead that is already closed.`,
      `load ${unit.id} stories`,
      LOADED,
      ph,
    ),
  );

// ---------- an epic's browser test story ----------
// Every epic ends with one: light loop, last in the stack, so it waits on all the
// epic's other stories. The planner is told to write it; this makes sure of it.
// A plan without one gets one built from the epic's part of the phase test, and one
// in the wrong place or loop is put right. More than one is a plan nobody can guess at.
const browserTestStory = (unit, stories) => {
  let key = "BT";
  while (stories.some((s) => s.key === key)) key += "x";
  return {
    key,
    title: `Browser test for epic ${unit.id}`,
    description: `A test-only PR: one new Playwright test file under ${fe.browserTestPath} that walks this epic's part of the phase test, against a real server with seed data.`,
    acceptance: `The test follows these steps and checks what each one shows:\n${unit.testSteps}\nIt waits only on what the screen shows, never on a timer or a sleep.`,
    loop: "light",
    boards: [],
    duo: false,
    browserTest: true,
  };
};
const withBrowserTest = (unit, planned) => {
  const tests = planned.filter((s) => s.browserTest);
  if (tests.length > 1)
    return { problem: `the epic plan has ${tests.length} browser test stories (${tests.map((s) => s.key).join(", ")}); it must have exactly one` };
  const others = planned.filter((s) => !s.browserTest);
  if (!tests.length) {
    log(`${unit.id}: the epic plan has no browser test story; one was added from the phase plan's steps for this epic`);
    return { stories: [...others, browserTestStory(unit, others)] };
  }
  const test = tests[0];
  if (test.loop !== "light" || planned[planned.length - 1] !== test)
    log(`${unit.id}: browser test story ${test.key} was moved to the end of the stack, in the light loop`);
  return { stories: [...others, { ...test, loop: "light", duo: false }] };
};
// What the light loop is told on top of the story: how this test is verified.
const browserTestTask = (unit) => `This story is the browser test for epic ${unit.id}: a test-only PR. Write one new Playwright test file under ${fe.browserTestPath}, and change no code outside the tests.
The steps it follows, from the phase plan:
${unit.testSteps}
How to verify it: start the server with seed data and the app locally, the way the "Frontend" section of the repo config says (start the server: ${fe.startServer}; start the app: ${fe.startApp}; base URL: ${fe.baseUrl}), never against a fake. Then run ONLY your new test file, by name, built from the harness's command (${fe.browserTestCommand}) narrowed to that one file, and repeat until it passes. Stop every process you started.
Never run the whole browser suite locally: CI runs all of it on the pull request, and a failure there is dealt with there.
The test waits on what the screen shows, never on a timer or a sleep: no waitForTimeout, setTimeout, sleep, or retry loop on a delay.
If a step cannot pass because the app is wrong, do not bend the test to fit: say what the app does instead, and stop.`;

// ---------- one story ----------
const loopArgs = (s, started, unit, loop) => {
  const wt = started.worktree;
  const base = {
    repo: wt,
    baseRef: started.baseRef,
    defaultBranch,
    taskId: s.id,
    // The tags are appended here too, so every loop agent sees them whatever the bead says.
    task: `${started.task}\n\n${tagsText(s, wt)}${s.browserTest ? `\n\n${browserTestTask(unit)}` : ""}`,
    // One decisions file per parent epic; the sweep's stories sit under the phase epic.
    decisionsPath: at(wt, rel.decisions(unit.parent)),
    configPath: at(wt, rel.config),
    settledPaths: [
      at(wt, rel.design),
      at(wt, rel.phasePlan),
      ...(unit.planPath ? [at(wt, unit.planPath)] : []),
    ],
  };
  if (loop === "light") return base;
  const full = { ...base, rubricPath: `${loopDir}/rubric.md` };
  if (loop === "full") return full;
  const backend = { ...full, testRubricPath: `${backendLoopDir}/test-rubric.md` };
  if (loop === "backend") return backend;
  return {
    ...backend,
    frontendRubricPath: `${frontendLoopDir}/frontend-rubric.md`,
    stylePath: at(wt, fe.stylePath),
    boards: boardsText(s, wt),
    sizes: sizesOf(s),
    sizesSource: "task",
    shotsDir: storyShots(s.id),
  };
};

const settled = (r) =>
  r && ["approved", "approved without final review", "settled by triage"].includes(r.outcome);

const escalate = (s, headline, detail) =>
  ops(
    `Story ${s.id} is escalated to Dan: ${headline}
bd update ${s.id} --append-notes "Front-end phase workflow escalated: ${headline}"; bd label add ${s.id} human.
Then send Dan a push notification (find the PushNotification tool with ToolSearch; skip silently if there is none): "Calcify ${KEY}: ${s.id} escalated: ${headline}".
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

// A rework nobody reviewed leaves the story's screenshots older than its code. Dan's look
// check is on the screenshots, so they are taken again; nothing is reviewed.
const finalShots = (id) => `${storyShots(id)}/final`;
const retakeShots = async (s, started) => {
  const taken = await agent(
    `Repo: ${started.worktree} (the worktree of story ${s.id}, on its branch). Repo config: ${at(started.worktree, rel.config)}; its "Frontend" section says how to start the server with seed data and the app, the base URL, and how several instances run side by side: other agents may be running the app right now.
Read-only on the repo: never edit, commit or push. Screenshots and any driver script go under ${finalShots(s.id)} and nowhere else.
This is not a review. The story was approved, then reworked, and its screenshots under ${storyShots(s.id)}/<size>/cycle-<n>/ predate that rework. Take them again so Dan sees the story as it will merge.
For each size, ${sizesOf(s).map(sizeText).join(", ")}: look at the screenshots of the latest cycle for that size, drive the app to each of the same screens and states, and save one screenshot of each, under the same file name, in ${finalShots(s.id)}/<the size's folder name as used beside it>/.
Raise no findings. If a screen or state can no longer be reached, say which in missing. If you could not run the app at all, set blocked and say what you tried.`,
    {
      label: `retake screenshots ${s.id}`,
      phase: "Stories",
      agentType: "dans-behavior-reviewer",
      model: "sonnet",
      schema: {
        type: "object",
        properties: {
          count: { type: "number", description: "screenshots saved" },
          missing: { type: "array", items: { type: "string" } },
          blocked: { type: "string", description: "empty unless the app could not be run" },
        },
        required: ["count", "missing"],
      },
    },
  );
  if (!taken || taken.blocked || !taken.count) {
    log(`${s.id}: its screenshots could not be taken again after the unreviewed rework`);
    return { ok: false, reason: (taken && taken.blocked) || "the agent died or saved nothing" };
  }
  return { ok: true, dir: finalShots(s.id), count: taken.count, missing: taken.missing };
};

// Runs a story's loop in its worktree. Returns the loop result plus the start info.
const buildStory = async (s, unit, parentBranch) => {
  const started = await inMain(() =>
    ops(
      `Start story ${s.id}.
- bd show ${s.id} --json; stop with ok false and the reason in error if it is closed or blocked by anything other than ${parentBranch ? "the story it stacks on" : "nothing"}.
- bd update ${s.id} --claim (a claim an earlier run of this workflow left is yours; carry on).
- git fetch origin. If an earlier run left the worktree ${worktreeOf(s.id)}, reuse it with its branch and whatever is committed there. If only a branch claude/${s.id}-* exists, locally or on origin, add the worktree for that branch. Otherwise git worktree add ${worktreeOf(s.id)} -b claude/${s.id}-<short slug of the title> ${parentBranch ? `origin/${parentBranch}` : `origin/${defaultBranch}`}.
- baseRef is git merge-base HEAD ${parentBranch ? `origin/${parentBranch}` : `origin/${defaultBranch}`}, run in the worktree, as a full sha.
${s.loop === "frontend" ? `- mkdir -p ${storyShots(s.id)}: the story's screenshots go there.\n` : ""}- task: the bead's title, description, acceptance criteria, design and notes, then the parent epic's title and description, as plain text.
${stillApproved(`docs/decisions/${KEY}`)}`,
      `start ${s.id}`,
      STARTED,
      "Stories",
    ),
  );
  if (!started || !started.ok)
    return { ok: false, notStarted: true, reason: (started && started.error) || "the start agent died" };
  if (started.approvedAt) return approvedEarlier(s, started);
  const headlineOf = (r) =>
    r ? `${r.outcome}${r.reason ? `: ${r.reason}` : ""}${r.stage ? ` at ${r.stage}` : ""}` : "loop died";
  // A frontend loop that could not run the app says why in "blocked"; an implementer
  // that needed a server change says so in its report. Neither is acted on here.
  const detailOf = (r) =>
    [
      r && r.blocked ? `A behaviour reviewer could not run the app:\n${r.blocked}` : "",
      (r && r.triage && r.triage.escalationReport) || JSON.stringify(r || {}).slice(0, 4000),
      s.loop === "frontend" ? `Screenshots so far: ${storyShots(s.id)}` : "",
    ]
      .filter(Boolean)
      .join("\n\n");
  // The loop starts from the top on the same branch, with Dan's answers in its task.
  const runLoop = async (answers) => {
    const withAnswers = (a) =>
      answers.length
        ? {
            ...a,
            task: `${a.task}\n\nThis story was escalated to Dan, and he answered. His answers bind everyone, above the decisions file; triage records each in the decisions file as "decided by Dan". The branch already holds the work done before he answered: change it to fit.\n${answers.map((x, i) => `Escalation ${i + 1}:\n${x.asked}\nDan's answer, verbatim:\n${x.answer}`).join("\n\n")}`,
          }
        : a;
    let r = await workflow({ scriptPath: script(s.loop) }, withAnswers(loopArgs(s, started, unit, s.loop)));
    if (s.loop === "light" && r && r.outcome === "promote") {
      log(`${s.id}: light review promoted it to the full loop (${r.reason})`);
      r = await workflow(
        { scriptPath: script("full") },
        { ...withAnswers(loopArgs(s, started, unit, "full")), startAt: "review" },
      );
    }
    return r;
  };
  let result;
  // Set when Dan was asked and the story stays stopped: he has been told already.
  let unanswered = null;
  const answers = [];
  // A throw here is the workflow's own fault (unreadable script, syntax error), not the
  // story's: report it as fatal so the run stops with the error instead of escalating.
  try {
    result = await runLoop(answers);
    // An escalation waits for Dan instead of ending the story: the stories stacked on it
    // wait with it, and the rest of the run goes on.
    while (result && result.outcome === "escalated" && answers.length < MAX_ANSWERS) {
      const asked = await askDan(s.id, headlineOf(result), detailOf(result), "Stories");
      if (!asked) break;
      if (!asked.answered || asked.stop) {
        unanswered = asked.stop ? "Dan said to leave it stopped" : `no answer from Dan in ${ANSWER_HOURS} hours`;
        break;
      }
      log(`${s.id}: Dan answered the escalation; the loop starts again with his answer`);
      answers.push({ asked: detailOf(result), answer: asked.answer });
      result = await runLoop(answers);
    }
  } catch (e) {
    return { ok: false, fatal: `${s.id}: the ${s.loop} loop did not run: ${e && e.message ? e.message : e}` };
  }
  if (!settled(result)) {
    const headline = headlineOf(result);
    if (unanswered) return { ok: false, reason: `${headline} (${unanswered})`, started, result };
    await escalate(s, headline, detailOf(result));
    return { ok: false, reason: headline, started, result };
  }
  if (s.loop === "frontend" && result.outcome === "approved without final review")
    result.finalShots = await retakeShots(s, started);
  return { ok: true, started, result };
};

// The full and light loops review in one piece; the backend and frontend loops return
// a code review, a test review and, for the frontend, one behaviour review per size.
const findingsOf = (review) =>
  !review
    ? []
    : [
        ...(review.findings || []),
        ...((review.code && review.code.findings) || []),
        ...((review.tests && review.tests.findings) || []),
        ...(review.behavior || []).flatMap((b) => b.findings || []),
      ];

const deferredOf = (result) =>
  ((result && result.cycles) || [])
    .flatMap((c) =>
      findingsOf(c.review).map((f) => ({
        f,
        d: ((c.triage && c.triage.decisions) || []).find((x) => x.findingId === f.id),
      })),
    )
    .filter((x) => x.d && x.d.disposition === "defer")
    .map((x) => ({ title: x.f.title, refs: x.f.refs, observation: x.f.observation, risk: x.f.risk, reasoning: x.d.reasoning }));

// Friction claims the backend and frontend loops left deferred, each under its last ruling.
const deferredFrictionOf = (result) => {
  const last = new Map();
  for (const r of (result && result.frictionRounds) || [])
    for (const c of r.claims || []) {
      const ruling = ((r.triage && r.triage.decisions) || []).find((d) => d.claimId === c.id);
      last.set(c.id, { claim: c, ruling });
    }
  return [...last.values()].filter((x) => x.ruling && x.ruling.disposition === "defer");
};

const designGapsOf = (result) =>
  findingsOf(result && result.review)
    .filter((f) => /design gap/i.test(`${f.smell} ${f.title}`))
    .map((f) => `${f.title} (${f.refs})`);

// What the gate needs from a story's loop for Dan's look check.
const lookOf = (s, result) =>
  s.loop !== "frontend"
    ? {}
    : {
        screenshots: storyShots(s.id),
        sizes: sizesOf(s).map(sizeText),
        lookNotes: (result && result.lookNotes) || [],
        ...(result && result.behaviorSkipped ? { behaviorSkipped: result.behaviorSkipped } : {}),
        ...(result && result.outcome === "approved without final review"
          ? {
              screenshotsNote:
                result.finalShots && result.finalShots.ok
                  ? `the last rework was not reviewed; the screenshots were taken again after it and are in ${result.finalShots.dir}${result.finalShots.missing.length ? ` (could not reach: ${result.finalShots.missing.join("; ")})` : ""}`
                  : `the screenshots predate the last rework, which was not reviewed, and taking them again failed: ${(result.finalShots && result.finalShots.reason) || "not tried"}`,
            }
          : {}),
        ...(result && result.approvedEarlier
          ? { screenshotsNote: "reviewed in an earlier run: its look notes are in that run's result, not this one" }
          : {}),
        ...(result && /server change needed/i.test(String(result.implReport || ""))
          ? { serverChangeNeeded: "the implementer's report has a \"Server change needed\" section; nobody acted on it" }
          : {}),
      };

const ciNote = `CI runs the server's checks, builds the front end, and runs its unit tests and the browser tests (${fe.browserTestPath}).`;
const ciFixRules = (s) => `Fix only what failed, as new commits (never amend or rebase: the branch is pushed), and re-run only the failing checks locally.
${ciNote}
${s.loop === "frontend" ? "This is a frontend story: never change the server. If the failure cannot be fixed without a server change, change nothing and say so.\n" : ""}${s.browserTest ? "This story is a test-only PR that adds one browser test file. A failure in that new file is yours to fix in the file; the rule below is for every browser test that was there before it. If the new test fails because the app is wrong, change nothing and say so.\n" : ""}A browser test that fails is fixed in the code it caught, not in the test. Change a browser test only when this story's acceptance criteria call for the new behaviour the test trips over, and say so in the commit body. Never make one pass by adding a timer or a sleep, or by loosening what it waits for.`;

// Push and open the stacked PR, without waiting for CI. Returns { ok, pr }.
const pushStory = (s, built, parentBranch) => {
  const { started, result } = built;
  const deferred = deferredOf(result);
  const friction = deferredFrictionOf(result);
  return ops(
    `Ship story ${s.id} from its worktree ${started.worktree} (branch ${started.branch}).
${result.approvedEarlier ? "" : `- bd update ${s.id} --append-notes "${REVIEW_NOTE} <the worktree's HEAD sha, in full>: ${s.loop} loop, ${result.outcome}, ${(result.cycles || []).length} review cycles${s.loop === "frontend" ? `. Screenshots: ${storyShots(s.id)}` : ""}."`}
${deferred.length ? `- File each deferred finding as a bead: bd create --type=task --priority=3 --labels ${LABEL} --deps discovered-from:${s.id} --title=<title> --description=<observation, risk, reasoning, refs>:\n${JSON.stringify(deferred, null, 2)}` : ""}
${friction.length ? `- File each deferred friction claim the same way. The title names the code and the knot; the description carries the claim's why, the test it would have needed, triage's reasoning and the lines left uncovered:\n${JSON.stringify(friction, null, 2)}` : ""}
- git push -u origin ${started.branch}.
- If the branch already has an open PR (gh pr list --head ${started.branch}), use it. Otherwise gh pr create --base ${parentBranch || defaultBranch} --head ${started.branch}, titled with the story's title. Body: the bead id, the acceptance criteria, the loop (${s.loop}) and its outcome, and "Stacked on ${parentBranch || defaultBranch}". Then add marchese29 as assignee (gh pr edit --add-assignee).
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
      `${level(started.worktree, started.branch, pr)}Wait for the checks on PR ${pr} (story ${s.id}): gh pr checks ${pr} --watch. ${ciNote} Report green, or red with the failing checks and the key log lines (gh run view --log-failed).`,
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
CI failed on PR ${ci.pr}. ${ciFixRules(s)}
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
After merging ${defaultBranch} in, CI failed on PR ${shipped.pr}. ${ciFixRules(s)}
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
      `Story ${s.id} merged as PR ${shipped.pr}. Tidy up: git worktree remove ${started.worktree} (if it refuses over leftover files, leave the worktree and say so). Leave ${shotsRoot} alone: the screenshots are for Dan.`,
      `tidy ${s.id}`,
    ),
  );
  return { ok: true };
};

// ---------- one unit (an epic or the Duo sweep) ----------
const unitResults = {};
const runUnit = async (unit, stories, loadPhase) => {
  const loaded = await loadStories(unit, stories, loadPhase);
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
      // Its screenshots, if it had any, are still where that run put them.
      out.push({
        id: s.id,
        loop: s.loop,
        outcome: "merged in an earlier run",
        ...(s.browserTest ? { browserTest: true } : {}),
        ...(s.loop === "frontend" ? { screenshots: storyShots(s.id), sizes: sizesOf(s).map(sizeText) } : {}),
      });
      continue;
    }
    if (stopped) {
      out.push({ id: s.id, loop: s.loop, outcome: `not started: stacks on ${stopped}` });
      continue;
    }
    const built = await buildStory(s, unit, parentBranch);
    if (built.fatal) {
      await parentMerged;
      return { ok: false, fatal: built.fatal, stories: out };
    }
    if (!built.ok) {
      stopped = s.id;
      out.push({
        id: s.id,
        loop: s.loop,
        outcome: built.notStarted ? "not started" : "escalated",
        reason: built.reason,
        ...(built.result ? lookOf(s, built.result) : {}),
      });
      continue;
    }
    const pushed = await pushStory(s, built, parentBranch);
    if (!pushed || !pushed.ok) {
      stopped = s.id;
      out.push({ id: s.id, loop: s.loop, outcome: "failed to push", reason: pushed && pushed.error });
      continue;
    }
    // The next story stacks on this branch now. In the background this one goes
    // to green, then merges once the story below it has.
    const below = parentMerged;
    const record = {
      id: s.id,
      loop: s.loop,
      pr: pushed.pr,
      ...(s.browserTest ? { browserTest: true } : {}),
      review: built.result.outcome,
      designGaps: designGapsOf(built.result),
      ...lookOf(s, built.result),
    };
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

const storyRules = `Tag every story with its loop, its boards and whether it needs the Duo sizes (workflow doc, sections 4 and 5):
- loop "frontend": every screen and interaction. It never changes the server and writes no browser tests: a story that would need either is planned wrong. Its acceptance criteria name the flows and the states (loading, empty, failed) a person can reach on its boards.
- loop "backend": server behaviour. The server was checked against this phase's boards, so expect few of these; never fold one into a frontend story. When the epic names a loop for its server stories, use the loop it names.
- loop "full": plumbing and scaffolding code, and test infrastructure.
- loop "light": config-like changes, one-liners, style file or loop config edits, and test-only PRs.
- browserTest: true only for an epic's browser test story; false for every other story.
- boards: the boards the story builds or changes, by the names in the phase plan. Every frontend story has at least one.
- duo: true only for a frontend story one of whose boards has a layout of its own on the Duo. Every frontend story is checked on the iPhone (${sizeText(IPHONE)}); a duo story also at ${DUO_SIZES.map(sizeText).join(", ")}. Everything else is only swept at the Duo sizes once, after the phase's stories have merged.
Write each story's loop, boards and sizes into the plan file beside it.`;

const epicPlanPrompt = (unit) => (findings) => `${house}
${frontendNote}
Plan epic ${unit.id} (lane ${unit.lane}) of front-end phase ${N}. Everything it waits on has merged and the main checkout was just pulled, so plan against the code there as it is.
Read bd show ${unit.id}, the phase plan ${at(repo, rel.phasePlan)}, the design ${at(repo, rel.design)}, sections 3 to 6 of ${at(repo, rel.workflowDoc)}, the phase's boards and the style file, and docs/decisions/${KEY}/.
Write ${at(repo, rel.epicPlan(unit.id))} (do not commit): the stories in stack order, each one reviewable PR that keeps to this epic, with acceptance criteria a test or a look at the screen can check.
${storyRules}
The plan always ends with exactly one browser test story, and it is the last story in the stack: loop "light", browserTest true, boards empty, duo false. It is a test-only PR that writes one new Playwright test file under ${fe.browserTestPath} for what this epic delivered. Its acceptance criteria carry this epic's part of the phase test, step by step, and say that the test waits only on what the screen shows, never on a timer or a sleep. Use the phase plan's words for the steps; where a story of yours makes a step more exact, say how, and drop none. No other story writes or changes a browser test. This epic's part of the phase test, from the phase plan:
${unit.testSteps}
${findings ? `Revise for these refute findings, and say in the file how each was handled:\n${JSON.stringify(findings, null, 2)}` : ""}`;

const syncMain = (what, ph) =>
  inMain(() =>
    ops(
      `In ${repo}: git pull --ff-only origin ${defaultBranch}. Change nothing else. ok is true when the checkout is at origin/${defaultBranch}.`,
      `sync main for ${what}`,
      DONE,
      ph,
    ),
  );
const commitPlan = (path, what, ph) =>
  inMain(() =>
    ops(
      `Commit ${path} alone to ${defaultBranch} (git pull --rebase first) and push. ok is true only when the commit is on origin/${defaultBranch}; return its sha.`,
      `commit ${what} plan`,
      DONE,
      ph,
    ),
  );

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
  const deps = await Promise.all(
    unit.after.map((id) => {
      const u = units.find((x) => x.id === id);
      return u ? runWhenReady(u) : Promise.resolve({ ok: true });
    }),
  );
  const blockedBy = unit.after.filter((_, i) => !deps[i].ok);
  if (blockedBy.length) return (unitResults[unit.id] = { ok: false, reason: `waits on stopped ${blockedBy.join(", ")}` });
  unit.planPath = rel.epicPlan(unit.id);
  const exists = planExists(unit.planPath);
  // The planner reads the main checkout, which merges on origin leave behind.
  const synced = await syncMain(unit.id, "Epics");
  if (!synced || !synced.ok)
    return (unitResults[unit.id] = {
      ok: false,
      reason: `could not bring the main checkout up to date: ${(synced && synced.error) || "the agent died"}`,
    });
  const planned = await planAndRefute({
    what: `epic ${unit.id}`,
    planPath: unit.planPath,
    planPrompt: epicPlanPrompt(unit),
    schema: EPIC_PLAN,
    ph: "Epics",
    exists,
    askBead: unit.id,
  });
  if (!planned.ok) {
    if (planned.stoppers)
      await stopForDan(unit.id, stopMessage(planned.reason, `epic ${unit.id}`), planned.stoppers, unit.planPath, "Epics");
    return (unitResults[unit.id] = { ok: false, ...planned });
  }
  if (!planned.plan.stories.length) return (unitResults[unit.id] = { ok: false, reason: "the epic plan has no stories" });
  // Checked on every run, so a plan committed by an earlier run is held to it too.
  // A plan with more than one browser test story is not committed: the next run plans again.
  const checked = withBrowserTest(unit, planned.plan.stories);
  if (checked.problem) return (unitResults[unit.id] = { ok: false, reason: checked.problem });
  const stories = checked.stories;
  if (!planned.existing) {
    const committed = await commitPlan(unit.planPath, unit.id, "Epics");
    // Story worktrees start from origin, so a plan that is not there binds nobody.
    if (!committed || !committed.ok)
      return (unitResults[unit.id] = {
        ok: false,
        reason: `committing the epic plan failed: ${(committed && committed.error) || "the agent died"}`,
      });
  }
  const boardless = stories.filter((s) => s.loop === "frontend" && !(s.boards || []).length).map((s) => s.key);
  if (boardless.length)
    log(`${unit.id}: frontend stories with no board (${boardless.join(", ")}): their behaviour reviewers have only the task and the style file`);
  log(`${unit.id}: ${stories.length} stories (${loopMix(stories)}; ${stories.filter((s) => sizesOf(s).length > 1).length} at Duo sizes)`);
  return (unitResults[unit.id] = await runUnit(unit, stories, "Epics"));
};

phase("Stories");
await parallel(units.map((u) => () => runWhenReady(u)));

// A unit with no result or a fatal error means the workflow broke, not the work:
// stop here with the errors, and skip the gate so no report lands on main.
const fatalOf = (us) =>
  us
    .filter((u) => !unitResults[u.id] || unitResults[u.id].fatal)
    .map((u) => (unitResults[u.id] ? unitResults[u.id].fatal : `${u.id}: no result`));
let fatal = fatalOf(units);
if (fatal.length) return { outcome: "failed", stage: "stories", errors: fatal, units: unitResults };

// ---------- Duo sweep ----------
// One pass over the whole phase at the four Duo sizes, once everything has merged.
// The stories whose boards have a Duo layout were already reviewed there against their
// boards; the sweep's bar for everything else is only that it does not look dumb.
// One round: its findings become stories, and nothing sweeps again after them.
// The sweep plan is committed even when it is empty, so a re-run does not sweep twice;
// to sweep again, delete it from the default branch.
phase("Duo sweep");
const SWEEP = "duo-sweep";
// The sweep's stories fix what it found and get no browser test story of their own.
const sweepUnit = { id: SWEEP, parent: phaseEpic, lane: "Duo sweep", after: [], planPath: rel.sweepPlan };
let sweep = { ran: false };
const unitsOk = units.every((u) => unitResults[u.id] && unitResults[u.id].ok);
const runSweep = async () => {
  const synced = await syncMain("the Duo sweep", "Duo sweep");
  if (!synced || !synced.ok) return { ran: false, reason: `could not bring the main checkout up to date: ${(synced && synced.error) || "the agent died"}` };
  let plan;
  let reviews = [];
  if (planExists(rel.sweepPlan)) {
    plan = await agent(
      `${house}
The Duo sweep of this phase already ran, and its plan is committed at ${at(repo, rel.sweepPlan)} and is settled. Read it and return it as structured data, exactly as written: add, drop and reword nothing, and change no file.`,
      { label: "read Duo sweep plan", phase: "Duo sweep", model: PLAN_MODEL, schema: SWEEP_PLAN },
    );
    if (!plan) return { ran: false, reason: "reading the Duo sweep plan failed" };
  } else {
    // The reviewers run the app from the main checkout, so they hold it between them.
    const raw = await inMain(() =>
      parallel(
        DUO_SIZES.map(
          (size) => () =>
            agent(
              `Repo: ${repo} (main checkout, branch ${defaultBranch}, everything of front-end phase ${N} merged). Repo config: ${at(repo, rel.config)}; its "Frontend" section says how to start the server with seed data and the app, the base URL, and how several instances run side by side: three other reviewers are running at other sizes right now.
Read-only on the repo: never edit, commit or push. Screenshots and any driver script go in ${sweepShots(size)} (mkdir -p it) and nowhere else.
This is the Duo sweep of a whole phase, not the review of one story. Your size: ${sizeText(size)}. A full pass.
The phase's boards, under ${at(repo, fe.boardsPath)}:
${JSON.stringify(phaseBoards, null, 2)}
The phase test, in words, epic by epic, which walks the phase's main flows:
${phaseTestSteps}
The style file: ${at(repo, fe.stylePath)}. The frontend rubric: ${frontendLoopDir}/frontend-rubric.md.
Drive every screen and flow these boards show, at your size, against the real server with seed data.
The bar is low and is only this: it does not look dumb at this size. A finding is something a person would wince at: content clipped or overlapping, a control off-screen or unreachable, a sideways scroll, a layout plainly broken or absurdly stretched, a screen that wastes the space so badly it reads as a mistake. The boards were drawn for the iPhone unless one has a Duo layout of its own, so a screen that is simply the iPhone layout with more room is fine. Do not compare spacing or look against the boards, do not raise taste, and do not re-review what works. Where a board does have a Duo layout, a screen that ignores it is a finding.
Every finding needs a screenshot that shows it. Keep one screenshot of every screen you judged, right or wrong: they go to Dan. If you could not run the app at all, set blocked and say what you tried.`,
              {
                label: `Duo sweep at ${size.name}`,
                phase: "Duo sweep",
                agentType: "dans-behavior-reviewer",
                schema: SWEEP_REVIEW,
              },
            ),
        ),
      ),
    );
    reviews = DUO_SIZES.map((size, i) => ({ size: sizeText(size), shotsDir: sweepShots(size), ...(raw[i] || { died: true }) }));
    const unseen = reviews.filter((r) => r.died || r.blocked);
    if (unseen.length)
      return {
        ran: false,
        reason: `the sweep could not look at ${unseen.map((r) => r.size).join(", ")}: ${unseen.map((r) => r.blocked || "the reviewer died").join("; ")}`,
        reviews,
      };
    const found = reviews.flatMap((r) => r.findings.map((f) => ({ size: r.size, ...f })));
    log(`Duo sweep: ${found.length} finding(s) across ${DUO_SIZES.length} sizes`);
    plan = await agent(
      `${house}
${frontendNote}
The Duo sweep looked at the whole of front-end phase ${N} at the four Duo sizes. The bar was only that nothing looks dumb there. Its findings, each with its size and screenshots:
${JSON.stringify(found, null, 2)}
Turn them into stories and write ${at(repo, rel.sweepPlan)} (do not commit): each finding, what becomes of it, and the stories in stack order. Look at the screenshots before you decide.
- The same defect seen at several sizes is one story. Group findings that one change fixes.
- Each story is one reviewable PR, in the light loop (a one-line or config-like fix, such as a single style rule) or the frontend loop (anything that changes how a screen lays out or behaves). No other loop: a finding that needs a server change, a design change or a new board is not a story; put it in notes for Dan.
- A frontend story names its boards and has duo true, so its fix is checked at the Duo sizes and on the iPhone. Its acceptance criteria say what the screen shows at which size once fixed, and that the iPhone layout is unchanged.
- A finding that is taste, or that does not clear the bar, becomes no story: put it in notes with why.
- No story here is a browser test story: browserTest is false on every one, and none writes or changes a browser test.
- No stories at all is a fine answer. Write the file anyway: it records that the sweep ran.
${storyRules}`,
      { label: "plan Duo sweep stories", phase: "Duo sweep", model: PLAN_MODEL, schema: SWEEP_PLAN },
    );
    if (!plan) return { ran: false, reason: "planning the Duo sweep's stories failed", reviews };
    const committed = await commitPlan(rel.sweepPlan, "Duo sweep", "Duo sweep");
    if (!committed || !committed.ok)
      return { ran: false, reason: `committing the Duo sweep plan failed: ${(committed && committed.error) || "the agent died"}`, reviews };
  }
  const wrongLoop = plan.stories.filter((s) => s.loop !== "light" && s.loop !== "frontend").map((s) => s.key);
  if (wrongLoop.length)
    return { ran: false, reason: `the Duo sweep plan puts stories ${wrongLoop.join(", ")} in a loop other than light or frontend`, reviews };
  const result = { ran: true, stories: plan.stories.length, notes: plan.notes, reviews, screenshots: `${shotsRoot}/duo-sweep` };
  if (!plan.stories.length) {
    unitResults[SWEEP] = { ok: true, stories: [] };
    return result;
  }
  log(`Duo sweep: ${plan.stories.length} stories (${loopMix(plan.stories)})`);
  const sweepStories = plan.stories.map((s) => ({ ...s, browserTest: false }));
  unitResults[SWEEP] = await runUnit(sweepUnit, sweepStories, "Duo sweep");
  return result;
};
if (!unitsOk) {
  sweep = { ran: false, reason: "some units stopped, so the phase is not all on the default branch yet" };
  log(`Duo sweep skipped: ${sweep.reason}`);
} else {
  try {
    sweep = await runSweep();
  } catch (e) {
    return { outcome: "failed", stage: "duo sweep", errors: [`${e && e.message ? e.message : e}`], units: unitResults };
  }
  if (!sweep.ran) log(`Duo sweep did not finish: ${sweep.reason}`);
}
fatal = unitResults[SWEEP] && unitResults[SWEEP].fatal ? [unitResults[SWEEP].fatal] : [];
if (fatal.length) return { outcome: "failed", stage: "duo sweep", errors: fatal, units: unitResults, sweep };

// ---------- gate ----------
phase("Gate");
const sweepOk = sweep.ran && (!unitResults[SWEEP] || unitResults[SWEEP].ok);
const allOk = unitsOk && sweepOk;
// One browser test per epic, written by the last story of the epic's stack.
const browserTests = units.map((u) => {
  const r = unitResults[u.id];
  const rec = ((r && r.stories) || []).find((x) => x.browserTest);
  const merged = !!(r && r.ok && rec && (rec.outcome === "merged" || rec.outcome === "merged in an earlier run"));
  return { epic: u.id, story: rec ? rec.id : null, pr: rec && rec.pr ? rec.pr : null, merged, steps: u.testSteps };
});
const testsMerged = browserTests.every((t) => t.merged);
const gate = await inMain(() =>
  agent(
    `${house}
${frontendNote}
Phase gate for front-end phase ${N}. It has two parts: a machine check, which you run, and Dan's look check, which you only prepare. ${allOk ? "Every unit merged and the Duo sweep is done." : "Some units stopped, or the Duo sweep did not finish; this is a partial report, and the gate does not pass."}
1. Machine check. git pull on ${defaultBranch} in ${repo}; install what the repo config says to. It has three parts, and all three must hold.
   a. Run the whole browser suite against a real server with seed data, started the way the Frontend section says, never against a fake: ${fe.browserTestCommand}. Every test in it must pass, this phase's and the earlier ones. Stop every process you started.
   b. Every epic of the phase has its browser test merged. What the workflow recorded is below (${testsMerged ? "every one merged" : "NOT every one merged, so the machine check fails"}); for each, find the test file its PR added under ${fe.browserTestPath} on ${defaultBranch} and confirm it is there and ran in part a. An epic whose test is missing fails the machine check.
${JSON.stringify(browserTests, null, 2)}
   c. Read the source of each of those test files: it must wait only on what the screen shows. Any fixed wait (waitForTimeout, setTimeout, a sleep, a retry loop on a delay) fails the machine check even when the suite is green; name the file and the lines. Each test must also follow its epic's steps above; a step it skips goes in the report.
2. Tidy the deferred-finding beads of this phase. Find them all: bd list --label ${LABEL}, beads with a discovered-from link to ${phaseEpic} or anything under it, and open beads created during this phase that name one of its stories or files. For each one:
   - add the ${LABEL} label if it is missing (bd label add <id> ${LABEL});
   - add the discovered-from link to the story or epic it came from if it is missing (bd dep add <id> <source> --type discovered-from), only when the bead's text or a decisions file names that source; if nothing names it, leave the link off and say so in the report;
   - if a story merged later in this phase already did what the bead asks, check the code on ${defaultBranch} to confirm it, then bd close <id> --reason="Done by <story id>: <where in the code>". When in doubt, leave it open and say why in the report.
3. Dan's look check: put the screenshot packs in one place. They are all under ${shotsRoot}, outside git: ${shotsRoot}/stories/<story id>/<size>/cycle-<n>/ for each frontend story (and ${shotsRoot}/stories/<story id>/final/<size>/ where they were taken again after an unreviewed rework: point Dan at those first), and ${shotsRoot}/duo-sweep/<size>/ for the sweep. List what is really there (find), and write ${shotsRoot}/index.md: for each frontend story in the unit results below, in the order Dan would walk the app, its title, bead and PR, its sizes, and for each size the screenshots to look at with one line on what each shows. A later cycle's screenshot of a screen replaces an earlier one of the same screen; list only the latest and say which cycle. Then the sweep's screenshots by size. Then every look note, with its size, what was seen and its screenshots: nothing was done about them. Mark a story whose screenshots predate its last rework, one whose behaviour review was skipped, and one that has no screenshots on disk. Move and delete no screenshot.
4. Write ${rel.report} (replace a report an earlier run left): first, everything the plans under docs/plans/${KEY}/ list under "Assumed without Dan", since he may overrule any of it; what was built; the boards covered; how the front end's modules are laid out now (a short tree with one line each); the decisions triage recorded (docs/decisions/${KEY}/), each marked "decided by triage"; every escalation with its reason and bead; the design gaps reviewers noted; any "server change needed" a frontend story reported; the Duo sweep: what it found, the stories that came of it and the notes that did not; the deferred-finding beads from step 2, with what the tidy changed on each; the machine check's result. End with a "Look check" section for Dan: where the index is (${shotsRoot}/index.md, by its full path), how many stories and look notes it holds, and that anything he rejects goes into the style file (${fe.stylePath}) as a note, which is his edit to make.
5. Commit the report alone to ${defaultBranch} and push.
6. For each child epic of ${phaseEpic} whose stories are all closed, bd close it. Leave ${phaseEpic} itself open: Dan closes it when he says go, after his look check. Then bd dolt push.
7. Send Dan a push notification (PushNotification via ToolSearch; skip if absent): "Calcify ${KEY}: ${allOk ? "at the gate. The screenshots are ready for your look check" : "stopped before the gate; see the report"}."
Unit results:
${JSON.stringify(unitResults, null, 2)}
Duo sweep:
${JSON.stringify(sweep, null, 2)}
passed is the machine check: true only when every unit merged, the Duo sweep finished and its stories merged, the whole browser suite passed on ${defaultBranch} against a real server with seed data, and every epic's browser test is merged and has no fixed wait. It says nothing about the look check, which is Dan's.`,
    { label: "phase gate", phase: "Gate", schema: GATE },
  ),
);

return {
  outcome:
    gate && gate.passed
      ? "machine check passed: waiting for Dan's look check; the phase epic is open"
      : "stopped: see report",
  gate,
  screenshots: shotsRoot,
  screenshotsIndex: gate && gate.screenshotsIndex,
  units: unitResults,
  browserTests: browserTests.map(({ steps, ...t }) => t),
  sweep,
};
