/* Shared improvement-plan modal: one source for index and privacy page. */
(function () {
  "use strict";
  var ID = "improvement-modal";
  var openSelector = "[data-improvement-open]";

  function html() {
    return '<div class="improvement-modal" id="' + ID + '" hidden role="dialog" aria-modal="true" aria-labelledby="improvement-modal-title">' +
      '<div class="improvement-modal-card">' +
        '<div class="improvement-modal-head"><p class="onb-kicker">数据与隐私</p><button class="improvement-close" type="button" aria-label="关闭">×</button></div>' +
        '<h3 id="improvement-modal-title">共享改进计划</h3>' +
        '<div class="improvement-points">' +
          '<div><b>会收集</b><span>功能是否成功、失败原因、题库校准与复盘反馈等脱敏数据。</span></div>' +
          '<div><b>不会收集</b><span>面试内容、录音、逐字稿、API Key等敏感数据。</span></div>' +
        '</div>' +
        '<p class="improvement-foot">关闭后不再新增上传。详见 <a href="/privacy.html">隐私说明</a>。</p>' +
        '<button class="improvement-done" type="button">知道了</button>' +
      '</div>' +
    '</div>';
  }

  function ensure() {
    var box = document.getElementById(ID);
    if (!box) {
      var holder = document.createElement("div");
      holder.innerHTML = html();
      box = holder.firstElementChild;
      document.body.appendChild(box);
    }
    return box;
  }

  function close(box) { if (box) box.hidden = true; }
  function open() {
    var box = ensure();
    box.hidden = false;
    var focus = box.querySelector(".improvement-done");
    if (focus) focus.focus();
  }

  document.addEventListener("click", function (event) {
    var trigger = event.target.closest ? event.target.closest(openSelector) : null;
    if (trigger) { event.preventDefault(); open(); return; }
    var box = document.getElementById(ID);
    if (!box) return;
    if (event.target === box || (event.target.closest && event.target.closest(".improvement-close, .improvement-done"))) {
      close(box);
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") close(document.getElementById(ID));
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ensure);
  else ensure();
})();
