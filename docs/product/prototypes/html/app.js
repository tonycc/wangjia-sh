const viewButtons = document.querySelectorAll("[data-view]");
const viewPanels = document.querySelectorAll(".view-panel");

function activateView(viewName) {
  viewButtons.forEach((button) => {
    button.classList.toggle("is-active", button.dataset.view === viewName);
  });

  viewPanels.forEach((panel) => {
    panel.classList.toggle("is-active", panel.id === `view-${viewName}`);
  });
}

viewButtons.forEach((button) => {
  button.addEventListener("click", () => activateView(button.dataset.view));
});

const screenButtons = document.querySelectorAll("[data-screen]");
const phoneScreens = document.querySelectorAll("[data-screen-panel]");

function activateScreen(screenName) {
  screenButtons.forEach((button) => {
    button.classList.toggle("is-active", button.dataset.screen === screenName);
  });

  phoneScreens.forEach((screen) => {
    screen.classList.toggle("is-active", screen.dataset.screenPanel === screenName);
  });
}

screenButtons.forEach((button) => {
  button.addEventListener("click", () => activateScreen(button.dataset.screen));
});

const adminButtons = document.querySelectorAll("[data-admin]");
const adminPages = document.querySelectorAll("[data-admin-panel]");

function activateAdminPage(pageName) {
  adminButtons.forEach((button) => {
    button.classList.toggle("is-active", button.dataset.admin === pageName);
  });

  adminPages.forEach((page) => {
    page.classList.toggle("is-active", page.dataset.adminPanel === pageName);
  });
}

adminButtons.forEach((button) => {
  button.addEventListener("click", () => activateAdminPage(button.dataset.admin));
});
