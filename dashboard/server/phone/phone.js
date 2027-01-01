// Everything here is shown as plain text, because agents write the proposals.
const view = document.getElementById("view");
const notice = document.getElementById("notice");
const refresh = document.getElementById("refresh");
// Characters that can reorder or hide text would make a change look different from what goes live.
const HIDDEN = /(?![\n\t])[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}]/gu;
const visible = text => String(text ?? "").replace(/\r\n/g, "\n").replace(HIDDEN, character =>
  `[U+${character.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}]`);
const kinds = { policy: "Rule", role: "Role", workflow: "Workflow" };
let shown = 0;

function el(tag, options = {}, ...children) {
  const { text, onclick, ...rest } = options;
  const node = Object.assign(document.createElement(tag), rest);
  if (text !== undefined) node.textContent = visible(text);
  if (onclick) node.addEventListener("click", onclick);
  node.append(...children.filter(Boolean));
  return node;
}

async function ask(path, body) {
  let reply;
  try {
    reply = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach your PC. Check that you're on your home Wi-Fi and that the dashboard is running.");
  }
  const data = await reply.json().catch(() => ({}));
  if (reply.ok) return data;
  const error = new Error(data.error || "Something went wrong. Try again.");
  error.signedOut = reply.status === 401;
  throw error;
}

function show(...nodes) {
  shown += 1;
  view.replaceChildren(...nodes.filter(Boolean));
  window.scrollTo(0, 0);
  return shown;
}

function failed(error) {
  if (error.signedOut) return signIn();
  notice.textContent = visible(error.message);
}

function signIn() {
  refresh.hidden = true;
  notice.textContent = "";
  const code = el("input", { className: "code", id: "code", inputMode: "numeric", autocomplete: "one-time-code", maxLength: 11, required: true });
  const submit = el("button", { className: "primary", text: "Connect this phone" });
  const form = el("form", { className: "card" },
    el("p", { text: "On your PC, open Data and settings in the dashboard, then choose Connect a phone. Enter the code it shows." }),
    el("label", { htmlFor: "code", text: "Code" }), code, submit);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    submit.disabled = true;
    try {
      await ask("/api/pair", { code: code.value });
      notice.textContent = "";
      await list();
    } catch (error) {
      notice.textContent = visible(error.message);
      code.select();
    } finally {
      submit.disabled = false;
    }
  });
  show(form);
}

async function list(message = "") {
  const turn = show(el("p", { text: "Loading…" }));
  notice.textContent = message;
  let data;
  try {
    data = await ask("/api/proposals");
  } catch (error) {
    if (turn !== shown) return;
    show();
    refresh.hidden = false;
    return failed(error);
  }
  if (turn !== shown) return;
  refresh.hidden = false;
  const waiting = data.organizations.filter(org => org.proposals.length || org.error);
  show(
    ...waiting.map(org => el("section", {},
      el("h2", { text: org.name }),
      org.error && el("p", { className: "bad", text: org.error }),
      ...org.proposals.map(item => el("button", { type: "button", className: "item", onclick: () => open(org, item) },
        el("strong", { text: item.position ? `${item.position}. ${item.name}` : item.name }),
        el("span", { text: item.summary }),
        el("span", { className: "quiet", text: `${kinds[item.kind] ?? item.kind} · ${new Date(item.created).toLocaleString()}` }))))),
    !waiting.length && el("p", { text: "Nothing is waiting for your review." }),
    el("section", {},
      el("h2", { text: "Your organizations" }),
      el("p", { className: "quiet", text: "Open one to browse its dashboard. Nothing can be changed there, and the Projects page needs your PC." }),
      ...data.organizations.map(org => el("a", { className: "item", href: `/o/${encodeURIComponent(org.id)}/` }, el("strong", { text: org.name })))),
    el("p", {}, el("button", { type: "button", text: "Sign out of this phone", onclick: () => ask("/api/sign-out", {}).then(signIn, failed) })),
  );
}

function change(file, diff) {
  const text = visible(diff).split("\n");
  // The file names above the first change also start with + and -.
  const start = text.findIndex(line => line.startsWith("@@"));
  const lines = text.map((line, index) => el("span", {
    className: index < start ? "" : { "+": "added", "-": "removed" }[line[0]] ?? "", textContent: line,
  }));
  return el("section", { className: "card" }, el("h3", { text: file }), el("pre", {}, ...lines));
}

async function open(org, item) {
  const back = el("button", { type: "button", text: "Back to the list", onclick: () => list() });
  const heading = el("h2", { text: item.name, tabIndex: -1 });
  refresh.hidden = true;
  notice.textContent = "";
  const turn = show(back, heading, el("p", { text: "Checking this change. This can take a few seconds…" }));
  heading.focus();
  const path = `/api/proposals/${encodeURIComponent(org.id)}/${encodeURIComponent(item.id)}`;
  let detail;
  try {
    detail = await ask(path);
  } catch (error) {
    if (turn !== shown) return;
    show(back, heading, el("button", { type: "button", text: "Try again", onclick: () => open(org, item) }));
    return failed(error);
  }
  if (turn !== shown) return;
  // The proposal can have changed since the list was loaded.
  heading.textContent = visible(detail.name);
  const files = Object.entries(detail.diffs);
  const actions = el("div", { className: "actions" });
  const act = async (action, body, done) => {
    actions.replaceChildren(el("p", { text: "Saving…" }));
    try {
      await ask(`${path}/${action}`, body);
      await list(done);
    } catch (error) {
      // The answer may have been lost after the change was made, so read the proposal again.
      if (error.signedOut) return signIn();
      await open(org, item);
      failed(error);
    }
  };
  const confirm = (question, label, className, run) => {
    const yes = el("button", { type: "button", className, text: label, onclick: run });
    actions.replaceChildren(el("p", { text: question }), el("button", { type: "button", text: "Cancel", onclick: choose }), yes);
    actions.scrollIntoView({ block: "end" });
    // A quick double tap must not answer the question as well.
    yes.disabled = true;
    setTimeout(() => { yes.disabled = false; yes.focus(); }, 600);
  };
  const choose = () => actions.replaceChildren(
    el("button", { type: "button", className: "danger", text: "Reject", onclick: () => confirm(
      "Reject this proposal? Nothing changes, and it can't be reopened.", "Yes, reject", "danger",
      () => act("reject", { updated: detail.updated }, `Rejected: ${visible(detail.name)}`)) }),
    el("button", { type: "button", className: "primary", text: "Approve", disabled: Boolean(detail.hold), onclick: () => confirm(
      `Approve and publish this to ${org.name}? It goes live now.`, "Yes, approve", "primary",
      () => act("approve", { revision: detail.revision }, `Approved: ${visible(detail.name)}`)) }),
  );
  choose();
  show(back, heading,
    el("p", { text: detail.summary }),
    el("p", { className: "quiet", text: `${kinds[detail.kind] ?? detail.kind} ${detail.target} · ${org.name} · from ${detail.author || "an unknown author"}` }),
    detail.position && el("p", { className: "quiet", text: `Number ${detail.position} of ${detail.total} to approve` }),
    detail.hold && el("p", { className: "warn", text: `Can't be approved here. ${detail.hold}` }),
    ...detail.warnings.map(text => el("p", { className: "warn", text })),
    detail.roles.length > 0 && el("p", { text: `Added to: ${detail.roles.join(", ")}` }),
    detail.team && el("p", { text: `Approving also adds this workflow to the team ${detail.team}.` }),
    detail.creates && !detail.team && el("p", { text: "Goes live without joining a team. To choose a team, use Studio on your PC." }),
    detail.activates && el("p", { text: "Approving also makes this new role active in the organization." }),
    detail.checks && el("p", { text: `Checks that pass: ${detail.checks.after} after this change, ${detail.checks.before} before.` }),
    detail.checks?.failing.length > 0 && el("p", { className: "bad", text: `Newly failing: ${detail.checks.failing.join(", ")}` }),
    el("h2", { text: "What changes" }),
    ...files.map(([file, diff]) => change(file, diff)),
    !files.length && el("p", { text: "No difference from the live version." }),
    actions,
  );
}

refresh.addEventListener("click", () => list());
void list();
