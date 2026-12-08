document.querySelectorAll(".starter-launch[data-stack][data-prompt]").forEach((link) => {
  const params = new URLSearchParams();
  params.set("stack", link.dataset.stack);
  params.set("prompt", link.dataset.prompt);
  params.set("track", link.dataset.track || "engineering");
  link.href = "/?" + params.toString();
});
