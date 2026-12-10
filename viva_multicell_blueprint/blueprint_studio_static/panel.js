// Blueprint Studio panel. The Studio is a full self-contained page
// (blueprint_studio.html) served from this plugin's static dir; the panel hosts it
// in an iframe so the rich UI stays a single artifact. The page derives its own
// core-API and plugin-API bases from its URL (see blueprint_studio.html), so no
// context threading is needed here.
//
// The loader calls this with a panel context:
//   ctx.el    the panel body element to render into
//   ctx.base  this plugin's static asset base ("/plugins/blueprint-studio/", base-path aware)
//
// In page mode the containing section has no fixed height, so an iframe at
// height:100% would collapse and clip the tall Studio. The page reports its
// content height via postMessage and we size the iframe to it — the Studio fills
// the panel, grows as actors/cards are added, and never clips or nests a scrollbar.
window.BlueprintStudioPanel = function (ctx) {
  var src = (ctx && ctx.base ? ctx.base : "/plugins/blueprint-studio/") + "blueprint_studio.html";
  var frame = document.createElement("iframe");
  frame.src = src;
  frame.title = "Blueprint Studio";
  frame.style.cssText = "border:0;width:100%;height:600px;display:block;";
  ctx.el.style.cssText = "padding:0;display:block;";
  ctx.el.innerHTML = "";
  ctx.el.appendChild(frame);
  window.addEventListener("message", function (e) {
    if (e.source === frame.contentWindow && e.data && e.data.type === "bp-studio-height") {
      frame.style.height = Math.max(600, e.data.height | 0) + "px";
    }
  });
};
