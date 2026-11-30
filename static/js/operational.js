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

  const enhanceNeedForm = () => {
    const root = document.querySelector("[data-need-form]");
    if (!root) return;

    const radios = Array.from(root.querySelectorAll('input[name="item_type"]'));
    const groups = {
      standard: root.querySelector('[data-need-type-fields="standard"]'),
      non_standard: root.querySelector('[data-need-type-fields="non_standard"]'),
    };
    const branchFields = {
      standard: root.querySelector('[data-need-branch-fields="standard"]'),
      non_standard: root.querySelector('[data-need-branch-fields="non_standard"]'),
    };
    const sharedBlock = root.querySelector("[data-need-shared-block]");
    const sharedFields = root.querySelector("[data-need-shared-fields]");
    const footer = root.querySelector("[data-need-footer]");
    const submit = root.querySelector("[data-final-submit]");
    const material = root.querySelector('[name="material"]');
    const unit = root.querySelector('[name="unit"]');
    const quantity = root.querySelector('[name="quantity"]');
    const countUnits = new Set(
      (root.dataset.countUnits || "")
        .split(",")
        .map((value) => value.trim().toLowerCase())
        .filter(Boolean)
    );

    if (!groups.standard || !groups.non_standard || !footer || !submit) return;

    const selectedType = () => {
      const checked = radios.find((radio) => radio.checked);
      return checked ? checked.value : "";
    };

    const syncCards = () => {
      radios.forEach((radio) => {
        const card = radio.closest(".choice-card");
        if (card) card.classList.toggle("is-selected", radio.checked);
      });
    };

    const applyType = (type) => {
      const valid = type === "standard" || type === "non_standard";
      Object.keys(groups).forEach((key) => {
        const active = valid && key === type;
        if (groups[key]) groups[key].hidden = !active;
        if (branchFields[key]) branchFields[key].disabled = !active;
      });
      if (sharedBlock) sharedBlock.hidden = !valid;
      if (sharedFields) sharedFields.disabled = !valid;
      footer.hidden = !valid;
      submit.disabled = !valid;
      syncCards();
      syncQuantityStep(type);
    };

    const syncQuantityStep = (type = selectedType()) => {
      if (!quantity) return;
      const selectedMaterial = material && material.options[material.selectedIndex];
      const activeUnit = type === "standard"
        ? (selectedMaterial ? selectedMaterial.dataset.unit : "")
        : (unit ? unit.value : "");
      quantity.step = countUnits.has((activeUnit || "").trim().toLowerCase())
        ? "1"
        : "0.01";
    };

    radios.forEach((radio) => {
      radio.addEventListener("change", () => applyType(selectedType()));
    });
    if (material) material.addEventListener("change", () => syncQuantityStep());
    if (unit) unit.addEventListener("input", () => syncQuantityStep());

    applyType(selectedType());
  };

  const init = () => {
    enhanceComboboxes();
    enhanceNeedForm();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
