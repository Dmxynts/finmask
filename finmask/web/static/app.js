(() => {
  let currentMode = "research";
  let textPlan = null;
  let lastSessionId = "";
  let fileState = {
    token: "",
    fileKind: "",
    plan: null,
    previews: [],
  };
  let restoreUploadFile = null;

  const $ = (id) => document.getElementById(id);

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Mode switching
  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      currentMode = btn.dataset.mode;
      if ($("raw-text").value.trim()) {
        analyzeText();
      }
      if (fileState.token) {
        analyzeExistingFileToken(fileState.token);
      }
    });
  });

  // Tab switching
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(btn.dataset.tab).classList.add("active");
      if (btn.dataset.tab === "audit-tab") {
        refreshAuditAndVaults();
      }
    });
  });

  // Load sample text
  $("btn-load-sample").addEventListener("click", async () => {
    const res = await fetch("/api/sample-text");
    const data = await res.json();
    $("raw-text").value = data.text;
    await analyzeText();
  });

  $("btn-analyze-text").addEventListener("click", analyzeText);
  $("btn-reanalyze-custom").addEventListener("click", analyzeText);

  async function analyzeText() {
    const text = $("raw-text").value;
    if (!text.trim()) return;
    const customTerms = $("custom-terms-input").value
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean);

    const res = await fetch("/api/analyze/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        mode: currentMode,
        custom_terms: customTerms,
      }),
    });
    textPlan = await res.json();
    renderTextPlan(text, textPlan);
    $("btn-mask-text").disabled = false;
  }

  function renderComplianceBanner(elId, summary) {
    const el = $(elId);
    if (!el || !summary || !summary.max_jrt0197_level) return;
    el.className = `compliance-banner lvl-${summary.max_jrt0197_level}`;
    if (summary.processing_nature === "irreversible_anon") {
      el.className = "compliance-banner lvl-ok";
    }
    el.innerHTML =
      `<strong>JR/T 0197 最高等级：<span class="lvl-badge ${escapeHtml(summary.max_jrt0197_level)}">${escapeHtml(summary.max_jrt0197_level)}</span></strong>` +
      ` &nbsp;|&nbsp; <strong>处理性质：</strong>${escapeHtml(summary.processing_nature_label || "")}` +
      `<div style="margin-top:4px;font-size:12px;"><strong>通道建议：</strong>${escapeHtml(summary.channel_recommendation || "")}</div>`;
  }

  function renderTextPlan(rawText, plan) {
    renderComplianceBanner("text-compliance-banner", plan.compliance_summary);
    const enabledForms = new Set();
    for (const ent of plan.entities) {
      if (ent.enabled) {
        enabledForms.add(ent.canonical);
        for (const a of ent.aliases) enabledForms.add(a);
      }
    }

    // Highlight box
    const box = $("highlight-preview");
    box.classList.remove("empty");
    const dets = [...(plan.detections || [])].sort((a, b) => a.start - b.start);
    let html = "";
    let cursor = 0;
    for (const d of dets) {
      if (d.start > cursor) {
        html += escapeHtml(rawText.slice(cursor, d.start));
      }
      const isDate = d.entity_type === "DATE";
      const active = isDate ? plan.date_shift_enabled : enabledForms.has(d.text);
      const cls = `hl-tag hl-${d.entity_type}${active ? "" : " hl-disabled"}`;
      html += `<span class="${cls}" title="${escapeHtml(d.entity_type)} (${escapeHtml(d.source)})">${escapeHtml(d.text)}</span>`;
      cursor = d.end;
    }
    if (cursor < rawText.length) {
      html += escapeHtml(rawText.slice(cursor));
    }
    box.innerHTML = html || escapeHtml(rawText);

    // Entity table
    const tbody = $("text-entity-tbody");
    if (!plan.entities.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted">未发现敏感实体</td></tr>`;
    } else {
      tbody.innerHTML = plan.entities
        .map((ent, idx) => {
          const aliasHtml = ent.aliases.length
            ? ent.aliases.map((a) => `<span class="pill">${escapeHtml(a)} → ${escapeHtml(ent.alias_placeholders[a] || "")}</span>`).join(" ")
            : `<span class="hint">-</span>`;
          const lvl = ent.jrt0197_level || "L2";
          return `
            <tr>
              <td><input type="checkbox" class="ent-toggle" data-idx="${idx}" ${ent.enabled ? "checked" : ""} /></td>
              <td><span class="lvl-badge ${escapeHtml(lvl)}" title="${escapeHtml(ent.jrt0158_level || "")} / ${escapeHtml(ent.nfra_category || "")}">${escapeHtml(lvl)}</span></td>
              <td><span class="pill">${escapeHtml(ent.entity_type)}</span></td>
              <td><strong>${escapeHtml(ent.canonical)}</strong></td>
              <td>${aliasHtml}</td>
              <td><code>${escapeHtml(ent.placeholder)}</code></td>
              <td>${ent.count}</td>
              <td>${escapeHtml((ent.sources || []).join(", "))}</td>
            </tr>
          `;
        })
        .join("");

      tbody.querySelectorAll(".ent-toggle").forEach((cb) => {
        cb.addEventListener("change", () => {
          const idx = Number(cb.dataset.idx);
          textPlan.entities[idx].enabled = cb.checked;
          renderTextPlan($("raw-text").value, textPlan);
        });
      });
    }

    const enabledCount = plan.entities.filter((e) => e.enabled).length;
    $("text-metrics").textContent = `识别 ${enabledCount} 组实体 | 耗时 ${plan.duration_ms} ms | 模式: ${currentMode === "research" ? "资管/投研" : "尽调/保密"}`;
  }

  // Mask text
  $("btn-mask-text").addEventListener("click", async () => {
    if (!textPlan) return;
    const irrev = $("text-irreversible").checked;
    const res = await fetch("/api/mask/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: $("raw-text").value,
        mode: currentMode,
        entities: textPlan.entities,
        date_shift_enabled: textPlan.date_shift_enabled,
        irreversible: irrev,
      }),
    });
    const data = await res.json();
    $("masked-text").value = data.masked_text;
    renderComplianceBanner("text-compliance-banner", data.compliance_summary);
    lastSessionId = data.reversible ? data.session_id : "";
    $("current-session-badge").textContent = data.reversible
      ? `Vault Session: ${data.session_id}`
      : `不可逆匿名化 (${data.session_id} · 无 Vault)`;
    $("current-session-badge").classList.remove("hidden");
    $("restore-session-id").value = lastSessionId;
    $("btn-copy-masked").disabled = false;
    $("btn-restore-text").disabled = !data.reversible;
    $("btn-fill-mock-ai").disabled = !data.reversible;
    if (!data.reversible) {
      $("restored-text").value = "（已开启不可逆匿名化，本地未落盘 Vault 映射表，不支持还原。）";
    }
  });

  $("btn-copy-masked").addEventListener("click", async () => {
    const val = $("masked-text").value;
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      $("btn-copy-masked").textContent = "已复制";
      setTimeout(() => ($("btn-copy-masked").textContent = "一键复制"), 1200);
    } catch {
      $("masked-text").select();
    }
  });

  $("btn-fill-mock-ai").addEventListener("click", () => {
    if (!textPlan) return;
    const org1 = textPlan.entities.find((e) => e.entity_type === "ORG" && e.enabled);
    const prod1 = textPlan.entities.find((e) => e.entity_type === "PRODUCT" && e.enabled);
    const per1 = textPlan.entities.find((e) => e.entity_type === "PERSON" && e.enabled);
    const orgPh = org1 ? org1.placeholder : "[ORG_01]";
    const orgAliasPh = org1 && org1.aliases.length ? org1.alias_placeholders[org1.aliases[0]] : orgPh;
    const prodPh = prod1 ? prod1.placeholder : "[PROD_01]";
    const perPh = per1 ? per1.placeholder : "[PER_01]";

    $("ai-reply-text").value =
      `【AI 合规分析结论】\n` +
      `1. 针对 ${prodPh} 拟投主体 ${orgPh}（简称 ${orgAliasPh}），建议由项目负责人 ${perPh} 补充核验其债务期限结构；\n` +
      `2. 结合中债估值及当前 LPR 走势，当前票面利率与久期匹配度处于合理区间。`;
  });

  $("btn-restore-text").addEventListener("click", async () => {
    if (!lastSessionId) return;
    const aiText = $("ai-reply-text").value || $("masked-text").value;
    const res = await fetch("/api/restore/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        masked_text: aiText,
        session_id: lastSessionId,
      }),
    });
    const data = await res.json();
    $("restored-text").value = data.restored_text;
  });

  // TAB 2: FILES
  $("file-input").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", currentMode);
    const res = await fetch("/api/analyze/file", { method: "POST", body: fd });
    const data = await res.json();
    applyFileAnalysis(data);
  });

  async function loadBuiltInDemo(kind) {
    const res = await fetch("/api/demo-files", { method: "POST" });
    const files = await res.json();
    const token = files[kind].file_token;
    await analyzeExistingFileToken(token);
  }

  $("btn-demo-xlsx").addEventListener("click", () => loadBuiltInDemo("xlsx"));
  $("btn-demo-docx").addEventListener("click", () => loadBuiltInDemo("docx"));

  async function analyzeExistingFileToken(token) {
    const fd = new FormData();
    fd.append("file_token", token);
    fd.append("mode", currentMode);
    const res = await fetch("/api/analyze/file", { method: "POST", body: fd });
    const data = await res.json();
    applyFileAnalysis(data);
  }

  function applyFileAnalysis(data) {
    fileState.token = data.file_token;
    fileState.fileKind = data.file_kind;
    fileState.plan = data.plan;
    fileState.previews = data.previews || [];

    $("file-status").textContent = `已解析：${data.filename} | 耗时 ${data.plan.duration_ms} ms | 模式: ${currentMode === "research" ? "资管/投研" : "尽调/保密"}`;
    renderComplianceBanner("file-compliance-banner", data.plan.compliance_summary);
    $("btn-mask-file").disabled = false;
    $("btn-download-masked").classList.add("hidden");

    // Column plans for Excel/CSV
    const colCard = $("excel-col-card");
    const colTbody = $("excel-col-tbody");
    if (data.plan.column_plans && data.plan.column_plans.length) {
      colCard.classList.remove("hidden");
      colTbody.innerHTML = data.plan.column_plans
        .map((cp, idx) => `
          <tr>
            <td>${escapeHtml(cp.sheet)}</td>
            <td><code>${escapeHtml(cp.col_letter)}</code></td>
            <td><strong>${escapeHtml(cp.header)}</strong></td>
            <td><span class="hint">${escapeHtml((cp.sample_values || []).join(" / "))}</span></td>
            <td>
              <select class="col-action-sel" data-idx="${idx}">
                <option value="scale" ${cp.action === "scale" ? "selected" : ""}>scale (金额保比例缩放)</option>
                <option value="keep" ${cp.action === "keep" ? "selected" : ""}>keep (原样保留)</option>
                <option value="text_mask" ${cp.action === "text_mask" ? "selected" : ""}>text_mask (文本实体脱敏)</option>
                <option value="date_shift" ${cp.action === "date_shift" ? "selected" : ""}>date_shift (日期统一偏移)</option>
              </select>
            </td>
            <td><span class="hint">${escapeHtml(cp.reason)}</span></td>
          </tr>
        `)
        .join("");

      colTbody.querySelectorAll(".col-action-sel").forEach((sel) => {
        sel.addEventListener("change", () => {
          fileState.plan.column_plans[Number(sel.dataset.idx)].action = sel.value;
        });
      });
    } else {
      colCard.classList.add("hidden");
    }

    // File entities
    const entTbody = $("file-entity-tbody");
    if (!data.plan.entities.length) {
      entTbody.innerHTML = `<tr><td colspan="7" class="muted">未发现敏感实体</td></tr>`;
    } else {
      entTbody.innerHTML = data.plan.entities
        .map((ent, idx) => {
          const aliasHtml = ent.aliases.length
            ? ent.aliases.map((a) => `<span class="pill">${escapeHtml(a)}</span>`).join(" ")
            : `<span class="hint">-</span>`;
          const lvl = ent.jrt0197_level || "L2";
          return `
            <tr>
              <td><input type="checkbox" class="file-ent-toggle" data-idx="${idx}" ${ent.enabled ? "checked" : ""} /></td>
              <td><span class="lvl-badge ${escapeHtml(lvl)}" title="${escapeHtml(ent.jrt0158_level || "")}">${escapeHtml(lvl)}</span></td>
              <td><span class="pill">${escapeHtml(ent.entity_type)}</span></td>
              <td><strong>${escapeHtml(ent.canonical)}</strong></td>
              <td>${aliasHtml}</td>
              <td><code>${escapeHtml(ent.placeholder)}</code></td>
              <td>${ent.count}</td>
            </tr>
          `;
        })
        .join("");
      entTbody.querySelectorAll(".file-ent-toggle").forEach((cb) => {
        cb.addEventListener("change", () => {
          fileState.plan.entities[Number(cb.dataset.idx)].enabled = cb.checked;
        });
      });
    }
  }

  $("btn-mask-file").addEventListener("click", async () => {
    if (!fileState.token || !fileState.plan) return;
    const irrev = $("file-irreversible").checked;
    const res = await fetch("/api/mask/file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_token: fileState.token,
        mode: currentMode,
        entities: fileState.plan.entities,
        column_plans: fileState.plan.column_plans || [],
        date_shift_enabled: fileState.plan.date_shift_enabled,
        irreversible: irrev,
      }),
    });
    const data = await res.json();
    renderComplianceBanner("file-compliance-banner", data.compliance_summary);
    $("restore-session-id").value = data.reversible ? data.session_id : "";

    const dlBtn = $("btn-download-masked");
    dlBtn.href = `/api/download/${data.download_token}`;
    dlBtn.textContent = `下载 ${data.filename}`;
    dlBtn.classList.remove("hidden");

    const box = $("file-result-box");
    box.classList.remove("muted");
    if (data.details && data.details.ratio_proofs) {
      const kLabel = data.details.scale_factor === null ? "已丢弃（不可逆）" : data.details.scale_factor;
      const proofs = data.details.ratio_proofs
        .map(
          (rp) =>
            `<li><strong>${escapeHtml(rp.sheet)} · ${escapeHtml(rp.header)}</strong>：缩放前合计 ${rp.before_sum} → 缩放后合计 ${rp.after_sum}（系数 k=${kLabel}），各行占比最大误差 = <code>${rp.max_ratio_error.toExponential(2)}</code></li>`
        )
        .join("");
      box.innerHTML =
        `<div><strong>Session ID：</strong><code>${escapeHtml(data.session_id)}</code> | <strong>缩放系数 k：</strong><code>${kLabel}</code> | <strong>缩放单元格：</strong>${data.audit.scaled_cells_count} | <strong>日期偏移：</strong>${data.audit.shifted_dates_count}</div>` +
        `<ul>${proofs || "<li>无数值缩放列</li>"}</ul>`;
    } else {
      box.innerHTML =
        `<div><strong>Session ID：</strong><code>${escapeHtml(data.session_id)}</code> | <strong>耗时：</strong>${data.audit.duration_ms} ms</div>` +
        `<pre style="white-space:pre-wrap;margin-top:8px;">${escapeHtml(data.masked_preview || "")}</pre>`;
    }
  });

  $("restore-file-input").addEventListener("change", (e) => {
    restoreUploadFile = e.target.files[0] || null;
    $("restore-file-name").textContent = restoreUploadFile ? restoreUploadFile.name : "未选择文件";
    $("btn-restore-file").disabled = !restoreUploadFile;
  });

  $("btn-restore-file").addEventListener("click", async () => {
    const sid = $("restore-session-id").value.trim();
    if (!restoreUploadFile || !sid) return;
    const fd = new FormData();
    fd.append("file", restoreUploadFile);
    fd.append("session_id", sid);
    const res = await fetch("/api/restore/file", { method: "POST", body: fd });
    if (!res.ok) {
      alert("还原失败，请确认 Session ID 是否有效且未销毁");
      return;
    }
    const data = await res.json();
    const dl = $("btn-download-restored");
    dl.href = `/api/download/${data.download_token}`;
    dl.textContent = `下载还原文件 ${data.filename}`;
    dl.classList.remove("hidden");
  });

  // TAB 3: AUDIT & VAULT
  $("btn-refresh-vaults").addEventListener("click", refreshAuditAndVaults);

  async function refreshAuditAndVaults() {
    const [vRes, aRes] = await Promise.all([fetch("/api/vaults"), fetch("/api/audit")]);
    const vData = await vRes.json();
    const aData = await aRes.json();

    const vBody = $("vault-tbody");
    if (!vData.sessions.length) {
      vBody.innerHTML = `<tr><td colspan="6" class="muted">暂无活跃 Vault</td></tr>`;
    } else {
      vBody.innerHTML = vData.sessions
        .map(
          (s) => `
          <tr>
            <td><code>${escapeHtml(s.session_id)}</code></td>
            <td>${escapeHtml(s.mode)}</td>
            <td>${s.entity_count}</td>
            <td>${s.scaled_cells_count}</td>
            <td>${escapeHtml(s.created_at)}</td>
            <td><button class="btn danger small burn-btn" data-sid="${escapeHtml(s.session_id)}">阅后即焚</button></td>
          </tr>
        `
        )
        .join("");

      vBody.querySelectorAll(".burn-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sid = btn.dataset.sid;
          const bRes = await fetch(`/api/vaults/${encodeURIComponent(sid)}`, { method: "DELETE" });
          const bData = await bRes.json();
          if (bData.certificate) {
            const cb = $("burn-cert-banner");
            cb.classList.remove("hidden");
            cb.innerHTML =
              `<strong>✓ 合规销毁回执（Certificate of Destruction）</strong>：` +
              `Session <code>${escapeHtml(bData.certificate.session_id)}</code> 已于 ${escapeHtml(bData.certificate.burned_at)} ` +
              `全零覆写 <code>${bData.certificate.overwritten_bytes}</code> bytes 并解除链接（状态：${escapeHtml(bData.certificate.status)}）。`;
          }
          refreshAuditAndVaults();
        });
      });
    }

    const aBody = $("audit-tbody");
    if (!aData.records.length) {
      aBody.innerHTML = `<tr><td colspan="6" class="muted">暂无审计记录</td></tr>`;
    } else {
      aBody.innerHTML = aData.records
        .map((r) => {
          const lvl = r.max_jrt0197_level || "L1";
          const natureMap = {
            reversible_deid: "可逆去标识化",
            irreversible_anon: "不可逆匿名化",
            destroyed: "Vault已销毁",
          };
          const natureLabel = natureMap[r.processing_nature] || r.processing_nature || "-";
          return `
          <tr>
            <td>${escapeHtml(r.timestamp)}</td>
            <td><code>${escapeHtml(r.session_id)}</code></td>
            <td><span class="lvl-badge ${escapeHtml(lvl)}">${escapeHtml(lvl)}</span></td>
            <td>${escapeHtml(natureLabel)}</td>
            <td><code>${escapeHtml(JSON.stringify(r.entity_counts))}</code></td>
            <td>${r.duration_ms} ms</td>
          </tr>
        `;
        })
        .join("");
    }
  }
})();
