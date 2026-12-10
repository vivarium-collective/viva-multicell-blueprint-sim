// Blueprint Studio panel. The Studio is a full self-contained page
// (blueprint_studio.html) served from this plugin's static dir; the panel hosts it
// in an iframe so the rich UI stays a single artifact. The page derives its own
// core-API and plugin-API bases from its URL (see blueprint_studio.html), so no
// context threading is needed here.
//
// Default dock mode: the workbench equips the panel with its own popout (↗),
// dock-position and resize controls, so the user chooses panel-vs-window from the
// panel itself. The iframe fills the dock and scrolls internally.
//
// The loader calls this with a panel context:
//   ctx.el    the panel body element to render into
//   ctx.base  this plugin's static asset base ("/plugins/blueprint-studio/", base-path aware)
window.BlueprintStudioPanel = function (ctx) {
  var src = (ctx && ctx.base ? ctx.base : "/plugins/blueprint-studio/") + "blueprint_studio.html";
  var frame = document.createElement("iframe");
  frame.src = src;
  frame.title = "Blueprint Studio";
  frame.style.cssText = "border:0;width:100%;min-width:0;max-width:100%;height:100%;min-height:600px;display:block;";
  ctx.el.style.cssText = "padding:0;min-width:0;height:100%;display:flex;";
  ctx.el.innerHTML = "";
  ctx.el.appendChild(frame);
};
