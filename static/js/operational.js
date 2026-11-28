(() => {
  let idCounter = 0;

  const nextId = (base) => {
    let candidate = base;
    while (document.getElementById(candidate)) {
      idCounter += 1;
      candidate = `${base}-${idCounter}`;
    }
    return candidate;
  };

  const splitLabel = (text) => {
    const value = (text || "").trim();
    if (!value) return { primary: "No selection", secondary: "" };

    for (const separator of [" · ", " — ", " - "]) {
      const index = value.indexOf(separator);
      if (index > -1) {
        return {
          primary: value.slice(0, index).trim(),
          secondary: value.slice(index + separator.length).trim(),
        };
      }
    }
    return { primary: value, secondary: "" };
  };

  const isPlaceholderOption = (option, text) => {
    if (option.value !== "") return false;
    const value = (text || "").trim();
    return !value || /^-+$/.test(value) || value.startsWith("--");
  };

  const focusControlFor = (select) => {
    const wrapper = select.closest(".operational-combobox");
    return wrapper ? wrapper.querySelector('input[role="combobox"]') : null;
  };

  const enhanceSelect = (select) => {
    if (!select || select.dataset.operationalCombobox === "true") return;
    if (select.multiple || select.size > 1 || select.disabled) return;
    if (select.closest("[data-custom-select]")) return;
    if (select.dataset.noCombobox === "true") return;

    const options = Array.from(select.options);
    const originalId = select.id || nextId("operational-select");
    select.id = originalId;
    select.dataset.operationalCombobox = "true";

    const label = select.labels && select.labels[0]
      ? select.labels[0]
      : document.querySelector(`label[for="${originalId}"]`);

    const wrapper = document.createElement("div");
    wrapper.className = "search-combobox operational-combobox";
    select.parentNode.insertBefore(wrapper, select);
    wrapper.appendChild(select);
    select.classList.add("operational-combobox-native");
    select.setAttribute("tabindex", "-1");
    select.setAttribute("aria-hidden", "true");

    const inputId = nextId(`${originalId}-combobox`);
    const listId = nextId(`${originalId}-listbox`);
    const input = document.createElement("input");
    input.type = "text";
    input.id = inputId;
    input.className = "input";
    input.autocomplete = "off";
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", listId);

    if (label) {
      const labelId = label.id || nextId(`${originalId}-label`);
      label.id = labelId;
      input.setAttribute("aria-labelledby", labelId);
      input.placeholder = `Search ${label.textContent.trim().toLowerCase()}`;
      label.htmlFor = inputId;
    } else {
      input.placeholder = "Search options";
      input.setAttribute("aria-label", select.name || "Options");
    }

    const errorNode = document.getElementById(`${originalId}-error`);
    const hintNode = document.getElementById(`${originalId}-help`);
    const describedBy = [];
    if (errorNode) {
      describedBy.push(errorNode.id);
      input.setAttribute("aria-invalid", "true");
    }
    if (hintNode) describedBy.push(hintNode.id);
    if (describedBy.length) input.setAttribute("aria-describedby", describedBy.join(" "));

    const list = document.createElement("ul");
    list.className = "search-combobox-list";
    list.id = listId;
    list.setAttribute("role", "listbox");
    if (label) list.setAttribute("aria-label", label.textContent.trim());
    list.hidden = true;

    wrapper.appendChild(input);
    wrapper.appendChild(list);

    const entries = options.map((option, index) => {
      const rawText = (option.textContent || "").trim();
      const placeholder = isPlaceholderOption(option, rawText);
      const parts = splitLabel(rawText);
      const primary = placeholder ? "No selection" : parts.primary;
      const secondary = placeholder ? "" : parts.secondary;

      const item = document.createElement("li");
      item.className = "search-combobox-option";
      item.id = nextId(`${listId}-option-${index}`);
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", "false");
      item.dataset.value = option.value;
      item.dataset.search = (
        option.dataset.search || `${primary} ${secondary}`
      ).toLowerCase();
      item.dataset.label = placeholder ? "" : rawText;

      const primaryNode = document.createElement("span");
      primaryNode.className = "search-option-primary";
      primaryNode.textContent = primary;
      item.appendChild(primaryNode);

      if (secondary) {
        const secondaryNode = document.createElement("span");
        secondaryNode.className = "search-option-secondary";
        secondaryNode.textContent = secondary;
        item.appendChild(secondaryNode);
      }

      list.appendChild(item);
      return item;
    });

    let activeIndex = -1;
    let choosing = false;

    const visibleEntries = () => entries.filter((entry) => !entry.hidden);

    const selectedOption = () => select.options[select.selectedIndex];

    const syncInputToSelection = () => {
      const option = selectedOption();
      input.value = option && option.value ? (option.textContent || "").trim() : "";
    };

    const clearActive = () => {
      entries.forEach((entry) => {
        entry.classList.remove("is-active");
        entry.setAttribute("aria-selected", "false");
      });
      input.removeAttribute("aria-activedescendant");
    };

    const setActive = (entry) => {
      clearActive();
      const visible = visibleEntries();
      if (!entry || !visible.includes(entry)) {
        activeIndex = -1;
        return;
      }
      activeIndex = visible.indexOf(entry);
      entry.classList.add("is-active");
      entry.setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", entry.id);

      const top = entry.offsetTop;
      const bottom = top + entry.offsetHeight;
      if (top < list.scrollTop) list.scrollTop = top;
      if (bottom > list.scrollTop + list.clientHeight) {
        list.scrollTop = bottom - list.clientHeight;
      }
    };

    const clearNoResults = () => {
      const existing = list.querySelector(".search-no-suggestions");
      if (existing) existing.remove();
    };

    const showNoResults = (query) => {
      clearNoResults();
      if (visibleEntries().length) return;
      const message = document.createElement("li");
      message.className = "search-no-suggestions";
      message.setAttribute("role", "presentation");
      message.textContent = entries.length
        ? (query ? "No matches. Try a different search." : "No options available.")
        : "No options available.";
      list.appendChild(message);
    };

    const filter = (query) => {
      const needle = (query || "").trim().toLowerCase();
      entries.forEach((entry) => {
        entry.hidden = Boolean(needle) && !entry.dataset.search.includes(needle);
      });
      clearActive();
      showNoResults(needle);
    };

    const position = () => {
      const rect = input.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom;
      const spaceAbove = rect.top;
      wrapper.classList.toggle(
        "opens-up",
        spaceBelow < 230 && spaceAbove > spaceBelow
      );
    };

    const close = (resetInput = true) => {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      clearActive();
      clearNoResults();
      if (resetInput && !choosing) syncInputToSelection();
    };

    const open = (showAll = false) => {
      document.dispatchEvent(
        new CustomEvent("operational-combobox-open", { detail: wrapper })
      );
      if (showAll) {
        entries.forEach((entry) => {
          entry.hidden = false;
        });
        clearNoResults();
      } else {
        filter(input.value);
      }
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      position();
      const selected = entries.find(
        (entry) => entry.dataset.value === select.value && !entry.hidden
      );
      setActive(selected || visibleEntries()[0] || null);
    };

    const choose = (entry) => {
      if (!entry) return;
      choosing = true;
      select.value = entry.dataset.value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      input.value = entry.dataset.label;
      close(false);
      input.focus({ preventScroll: true });
      window.setTimeout(() => {
        choosing = false;
      }, 0);
    };

    input.addEventListener("focus", () => {
      if (choosing) return;
      open(true);
      input.select();
    });
    input.addEventListener("click", () => {
      if (!choosing) open(true);
    });
    input.addEventListener("input", () => {
      open(false);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (list.hidden) open(true);
        const visible = visibleEntries();
        if (!visible.length) return;
        if (event.key === "ArrowDown") {
          setActive(visible[activeIndex < visible.length - 1 ? activeIndex + 1 : 0]);
        } else {
          setActive(visible[activeIndex > 0 ? activeIndex - 1 : visible.length - 1]);
        }
      } else if (event.key === "Home" && !list.hidden) {
        event.preventDefault();
        setActive(visibleEntries()[0] || null);
      } else if (event.key === "End" && !list.hidden) {
        event.preventDefault();
        const visible = visibleEntries();
        setActive(visible[visible.length - 1] || null);
      } else if (event.key === "Enter") {
        event.preventDefault();
        if (!list.hidden) {
          const visible = visibleEntries();
          if (activeIndex >= 0 && visible[activeIndex]) choose(visible[activeIndex]);
        }
      } else if (event.key === "Escape") {
        event.preventDefault();
        close(true);
      } else if (event.key === "Tab") {
        close(true);
      }
    });

    entries.forEach((entry) => {
      entry.addEventListener("pointerdown", (event) => {
        event.preventDefault();
        choose(entry);
      });
    });

    document.addEventListener("pointerdown", (event) => {
      if (!wrapper.contains(event.target)) close(true);
    });
    document.addEventListener("operational-combobox-open", (event) => {
      if (event.detail !== wrapper) close(true);
    });
    document.addEventListener("operational-combobox-close-all", () => close(true));

    syncInputToSelection();
    if (!options.length) {
      input.placeholder = "No options available";
    }
  };

  const enhanceComboboxes = () => {
    document
      .querySelectorAll("form[data-operational-form] select")
      .forEach((select) => enhanceSelect(select));
  };

  const enhanceDiscardConfirmation = () => {
    document.querySelectorAll("[data-confirm-discard]").forEach((link) => {
      link.addEventListener("click", (event) => {
        const form = link.closest("form");
        if (!form) return;
        const hasValue = Array.from(form.elements).some((field) => {
          if (!field.name || field.disabled || field.type === "hidden") return false;
          if (field.type === "radio" || field.type === "checkbox") return field.checked;
          return String(field.value || "").trim() !== "";
        });
        if (
          hasValue &&
          !window.confirm(
            "Changing material type will discard the values entered for this type. Continue?"
          )
        ) {
          event.preventDefault();
        }
      });
    });
  };

  const enhanceFormSteps = () => {
    document.querySelectorAll("[data-form-steps]").forEach((container) => {
      const steps = Array.from(container.querySelectorAll("[data-form-step]"));
      if (steps.length < 2) return;

      const progress = container.querySelector("[data-form-progress]");
      const status = container.querySelector("[data-step-status]");
      const review = container.querySelector("[data-review-list]");
      const progressItems = progress
        ? Array.from(progress.querySelectorAll("[data-step-indicator]"))
        : [];
      const wizardType =
        container.dataset.wizardType ||
        container.querySelector('input[name="item_type"]')?.value ||
        "standard";

      if (progress) progress.hidden = false;
      if (review) review.hidden = false;
      container
        .querySelectorAll("[data-step-nav]")
        .forEach((nav) => {
          nav.hidden = false;
        });
      container.classList.add("is-enhanced");

      let current = 1;

      const stepLabel = (number) => {
        const item = progressItems.find(
          (entry) => Number(entry.dataset.stepIndicator) === number
        );
        const label = item ? item.querySelector("b") : null;
        return label ? label.textContent.trim() : `Step ${number}`;
      };

      const setStepError = (step, message) => {
        const box = step.querySelector("[data-step-error]");
        if (!box) return;
        box.textContent = message || "";
        box.hidden = !message;
      };

      const clearStepError = (step) => setStepError(step, "");

      const focusInvalid = (step, selector) => {
        const field = step.querySelector(selector);
        if (!field) return;
        const control = field.tagName === "SELECT" ? focusControlFor(field) : field;
        if (control) control.focus({ preventScroll: false });
      };

      const fieldLabel = (field) => {
        if (field.labels && field.labels.length) return field.labels[0].textContent.trim();
        return field.name || "field";
      };

      const validateStep = (number) => {
        const step = steps.find((entry) => Number(entry.dataset.formStep) === number);
        if (!step) return true;
        clearStepError(step);

        if (number === 1) {
          if (wizardType === "standard") {
            const material = step.querySelector('select[name="material"]');
            if (!material || !material.value) {
              setStepError(step, "Select a standard material before continuing.");
              focusInvalid(step, 'select[name="material"]');
              return false;
            }
          } else {
            const description = step.querySelector('[name="description"]');
            const unit = step.querySelector('[name="unit"]');
            if (!description || !description.value.trim()) {
              setStepError(step, "Enter the non-standard material description.");
              focusInvalid(step, '[name="description"]');
              return false;
            }
            if (!unit || !unit.value.trim()) {
              setStepError(step, "Enter the unit of measure for the non-standard material.");
              focusInvalid(step, '[name="unit"]');
              return false;
            }
          }
        }

        if (number === 2) {
          const invalid = [];
          step.querySelectorAll("input, select, textarea").forEach((field) => {
            if (field.disabled || field.type === "hidden" || field.hidden) return;
            if (field.closest("[hidden]")) return;
            if (!field.checkValidity()) invalid.push(field);
            if (field.name === "quantity" && Number(field.value) <= 0) invalid.push(field);
          });
          if (invalid.length) {
            const unique = Array.from(new Set(invalid));
            setStepError(
              step,
              `Complete: ${unique.map((field) => fieldLabel(field)).join(", ")}.`
            );
            const first = unique[0];
            const control = first.tagName === "SELECT" ? focusControlFor(first) : first;
            if (control) control.focus({ preventScroll: false });
            return false;
          }
        }

        return true;
      };

      const addReviewRow = (label, value) => {
        const dt = document.createElement("dt");
        dt.textContent = label;
        const dd = document.createElement("dd");
        dd.textContent = value && String(value).trim() ? String(value).trim() : "—";
        review.appendChild(dt);
        review.appendChild(dd);
      };

      const updateReview = () => {
        if (!review) return;
        review.textContent = "";

        const itemLabel =
          wizardType === "non_standard"
            ? "Non-standard material"
            : "Standard material";

        const material = container.querySelector('select[name="material"]');
        const materialText = material && material.value
          ? (material.options[material.selectedIndex]?.textContent || "").trim()
          : "";
        const description = container.querySelector('[name="description"]');
        const unit = container.querySelector('[name="unit"]');
        const department = container.querySelector('select[name="department"]');
        const departmentText = department && department.value
          ? (department.options[department.selectedIndex]?.textContent || "").trim()
          : "";
        const quantity = container.querySelector('[name="quantity"]');
        const neededBy = container.querySelector('[name="needed_by"]');
        const area = container.querySelector('[name="area"]');
        const specification = container.querySelector('[name="specification"]');
        const purpose = container.querySelector('[name="purpose"]');

        addReviewRow("Item type", itemLabel);
        if (wizardType === "non_standard") {
          addReviewRow("Material", description ? description.value : "");
          addReviewRow("Unit", unit ? unit.value : "");
        } else {
          addReviewRow("Material", materialText);
        }
        addReviewRow("Department", departmentText);
        addReviewRow("Area / machine", area ? area.value : "");
        addReviewRow("Quantity", quantity ? quantity.value : "");
        addReviewRow("Required by", neededBy ? neededBy.value : "");
        addReviewRow("Specification", specification ? specification.value : "");
        addReviewRow("Purpose", purpose ? purpose.value : "");
      };

      const showStep = (number, focus = true) => {
        current = Math.min(Math.max(1, number), steps.length);
        steps.forEach((step) => {
          const active = Number(step.dataset.formStep) === current;
          step.hidden = !active;
          step.classList.toggle("is-active", active);
        });
        progressItems.forEach((item) => {
          const itemNumber = Number(item.dataset.stepIndicator);
          const isCurrent = itemNumber === current;
          item.classList.toggle("is-current", isCurrent);
          item.classList.toggle("is-complete", itemNumber < current);
          if (isCurrent) item.setAttribute("aria-current", "step");
          else item.removeAttribute("aria-current");
          const state = isCurrent
            ? "current"
            : itemNumber < current
              ? "complete"
              : "upcoming";
          item.setAttribute(
            "aria-label",
            `Step ${itemNumber} of ${steps.length}: ${stepLabel(itemNumber)} (${state})`
          );
        });
        if (status) {
          status.textContent = `Step ${current} of ${steps.length}: ${stepLabel(current)}`;
        }
        if (review && current === steps.length) updateReview();
        const activeStep = steps.find((entry) => Number(entry.dataset.formStep) === current);
        if (activeStep && focus) {
          activeStep.scrollIntoView({ block: "nearest" });
          const title = activeStep.querySelector(".step-title");
          if (title) title.focus({ preventScroll: true });
        }
      };

      container.querySelectorAll("[data-next-step]").forEach((button) => {
        button.addEventListener("click", () => {
          if (validateStep(current)) showStep(current + 1);
        });
      });
      container.querySelectorAll("[data-prev-step]").forEach((button) => {
        button.addEventListener("click", () => showStep(current - 1));
      });

      steps.forEach((step) => {
        step.addEventListener("input", () => clearStepError(step));
        step.addEventListener("change", () => clearStepError(step));
      });

      container.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.defaultPrevented) return;
        const target = event.target;
        if (!target || target.tagName === "TEXTAREA" || target.type === "submit") return;
        if (target.tagName === "BUTTON" || target.tagName === "A") return;
        if (!target.closest("[data-form-step]")) return;
        const nextButton = container.querySelector(
          `[data-form-step="${current}"] [data-next-step]`
        );
        if (nextButton) {
          event.preventDefault();
          nextButton.click();
        }
      });

      const errorStep = steps.find((step) => step.querySelector(".err"));
      showStep(errorStep ? Number(errorStep.dataset.formStep) : 1, false);
    });
  };

  const init = () => {
    enhanceComboboxes();
    enhanceFormSteps();
    enhanceDiscardConfirmation();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
