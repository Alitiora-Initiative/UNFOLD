
const problemExamples = {
  inventory: {
    audience: "small-business",
    description: "I run a small shop or trading business. Product names, quantities, purchases and sales are kept in separate notebooks or spreadsheets. I need one simple tool to add products, record stock coming in and going out, see current quantities, search items, flag low stock and export my records. Keep it suitable for one person using one device first."
  },
  teaching: {
    audience: "teacher",
    description: "I prepare lessons repeatedly and spend too much time rebuilding weekly plans. I need a tool to organise subjects, topics, learning goals, activities, materials and lesson dates, then reuse or export a lesson plan. Do not store pupils' names, marks, health information or other student personal data."
  },
  creator: {
    audience: "creator",
    description: "I am a creator or freelancer managing brand enquiries and client projects. I need to record who contacted me, the proposed budget, deliverables, usage-rights questions to review, deadlines, approval status, invoice status and follow-up dates. Do not provide legal or tax advice and do not pretend to send invoices or messages."
  },
  volunteers: {
    audience: "community",
    description: "I help organise a community group or charity. Volunteer sign-ups, shifts and service hours are spread across sheets and paper. I need a simple roster to plan activities, record attendance and hours, see unfilled shifts and export a report. Keep personal data minimal and do not publish volunteers' details."
  },
  farm: {
    audience: "farmer",
    description: "I manage a farm or produce-trading activity. I need to record crop or product, harvest date, quantity, unit, grade, storage, sales and remaining stock, with simple summaries and exportable records. Do not invent live market prices, weather, buyers or payment status."
  },
  study: {
    audience: "student",
    description: "I am a student or job seeker trying to organise study sessions, topics, deadlines, job applications and next actions. I need a clear weekly planner, progress view, reminders shown inside the app and a way to export my plan. Keep it encouraging and usable on a phone."
  }
};

document.querySelectorAll(".starter-launch[data-stack][data-prompt]").forEach((link) => {
  const params = new URLSearchParams();
  params.set("stack", link.dataset.stack);
  params.set("prompt", link.dataset.prompt);
  params.set("track", link.dataset.track || "starter");
  link.href = "/?" + params.toString();
});

document.querySelectorAll(".problem-example[data-example]").forEach((button) => {
  button.addEventListener("click", () => {
    const example = problemExamples[button.dataset.example];
    if (!example) return;
    document.getElementById("problem-audience").value = example.audience;
    document.getElementById("problem-description").value = example.description;
    document.getElementById("problem-description").focus();
    document.getElementById("problem-builder-message").textContent =
      "Example loaded. Edit the details so the tool matches your real workflow.";
  });
});

document.getElementById("problem-builder").addEventListener("submit", (event) => {
  event.preventDefault();
  const audienceSelect = document.getElementById("problem-audience");
  const audience = audienceSelect.options[audienceSelect.selectedIndex].textContent;
  const description = document.getElementById("problem-description").value.trim();
  const output = document.getElementById("problem-output").value;
  const message = document.getElementById("problem-builder-message");
  if (description.length < 20) {
    message.textContent = "Please describe the problem in at least 20 characters.";
    return;
  }

  let stack;
  let prompt;
  if (output === "python") {
    stack = "Python CLI tool";
    prompt = [
      "Create a practical Python 3.12 command-line tool for this audience: " + audience + ".",
      "Problem and desired outcome: " + description,
      "Use only the Python standard library. Design a simple command structure with --help, clear validation, helpful errors, safe local data storage and explicit import/export where relevant.",
      "Include meaningful unittest coverage, a complete README with exact run and test commands, and examples using clearly labelled synthetic data only.",
      "Do not invent integrations, send messages, process payments, connect to external services, or claim that an external action occurred. Do not request secrets or include real personal data. Keep the tool focused, maintainable and accessible to a beginner."
    ].join("\n\n");
  } else {
    stack = "Vanilla HTML, CSS and JavaScript";
    prompt = [
      "Create a complete, useful, mobile-first browser application for this audience: " + audience + ".",
      "Problem and desired outcome: " + description,
      "Use semantic HTML, responsive CSS and dependency-free classic JavaScript only. No build system, external packages or remote service is needed for this first version.",
      "Implement the actual workflow end to end: clear navigation, create/edit/delete records as appropriate, search/filter, validation, useful empty states, accessible labels, keyboard support, understandable errors and a summary that updates from saved records.",
      "Persist non-sensitive user-entered records in browser localStorage. Show a visible notice that data stays in this browser and is not cloud-synced. Provide a working JSON backup export and restore/import. Add CSV export when the data is naturally tabular. Confirm destructive actions before clearing data.",
      "Start with an empty state. A separate Load sample data action may add clearly labelled synthetic examples; never present sample records as real users or live business information.",
      "Include a root README explaining setup, use, local data limits, backup/restore and how to verify the application. Include a repeatable JavaScript test or validation script. Implement every visible control; do not leave TODOs, dead buttons, fake integrations or claims of sent messages, accepted payments, live prices or cloud backup.",
      "Do not collect passwords, payment credentials, children's personal data, medical data or other sensitive information. Treat this as a local prototype, not a production system for regulated or confidential records.",
      "Keep the project small, coherent and suitable for someone with no programming background to inspect and modify."
    ].join("\n\n");
  }

  const params = new URLSearchParams();
  params.set("stack", stack);
  params.set("prompt", prompt);
  params.set("track", "problem-studio");
  window.location.href = "/?" + params.toString();
});
