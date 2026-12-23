/**
 * 手指松开时界面变了，随后的 mousedown 和 click 会落到新出现的按钮或输入框上。
 * 拦掉这一次点按剩余的事件；下一次按下时恢复。
 */
export function swallowClick() {
  const stop = (event: Event) => {
    event.stopPropagation();
    event.preventDefault();
    if (event.type === "click") done();
  };
  const done = () => {
    window.removeEventListener("mousedown", stop, true);
    window.removeEventListener("click", stop, true);
    window.removeEventListener("pointerdown", done, true);
  };
  window.addEventListener("mousedown", stop, true);
  window.addEventListener("click", stop, true);
  window.addEventListener("pointerdown", done, true);
}
