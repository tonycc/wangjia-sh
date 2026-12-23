import { expect, it, vi } from "vitest";
import { swallowClick } from "./swallowClick";

it("drops only the rest of the current tap", () => {
  const button = document.body.appendChild(document.createElement("button"));
  const clicked = vi.fn();
  button.addEventListener("click", clicked);
  const mousedown = () => button.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));

  swallowClick();
  expect(mousedown()).toBe(false);
  button.click();
  expect(clicked).not.toHaveBeenCalled();
  button.click();
  expect(clicked).toHaveBeenCalledTimes(1);

  // 长按不产生 click，下一次点按不受影响。
  swallowClick();
  button.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true }));
  expect(mousedown()).toBe(true);
  button.click();
  expect(clicked).toHaveBeenCalledTimes(2);
  button.remove();
});
