/* Presentación RCA de solo lectura; no ejecuta consultas ni acciones. */
(function (global) {
  "use strict";

  const limits = Object.freeze({
    NOC_S05: 60,
    PROMETHEUS_S04: 60,
    FRR_S02: 60,
    IA_S06: 30
  });

  const inventory = Object.freeze({
    NOC_S05: 19,
    PROMETHEUS_S04: 23,
    FRR_S02: 14,
    IA_S06: 2
  });

  const sources = Object.freeze({
    NOC_S05: "Monitor NOC",
    PROMETHEUS_S04: "Prometheus",
    FRR_S02: "FRRouting",
    IA_S06: "Inferencia ICMP"
  });

  const statuses = Object.freeze({
    RECENT_WINDOW: "Ventana reciente",
    HISTORICAL: "Resultado histórico",
    ABSTAIN_WINDOW: "Abstención temporal",
    FUTURE: "Fecha futura",
    INVALID: "Resultado inválido",
    NOT_STARTED: "Sin publicación inicial",
    UNAVAILABLE: "Proveedor no disponible"
  });

  const diagnoses = Object.freeze({
    NO_CANDIDATE: "Sin hipótesis identificadas",
    NO_CANDIDATE_WITH_GAPS: "Sin hipótesis; cobertura incompleta",
    HYPOTHESES: "Hipótesis no confirmadas",
    HYPOTHESES_WITH_GAPS: "Hipótesis con brechas de cobertura",
    ABSTAIN_WINDOW: "Abstención por ventana temporal"
  });

  const uncertainty = Object.freeze({
    SCOPED: "Delimitada",
    LIMITED: "Limitada",
    AMBIGUOUS: "Ambigua"
  });

  const dependence = Object.freeze({
    SAME_SOURCE: "Misma fuente",
    POTENTIALLY_SHARED_COLLECTOR: "Colector potencialmente compartido",
    DISTINCT_SOURCES_NOT_PROVEN_INDEPENDENT:
      "Fuentes distintas; independencia no acreditada"
  });

  const eligibility = Object.freeze({
    ELIGIBLE: "Elegible",
    MISSING: "Ausente",
    INVALID: "Inválida",
    FUTURE: "Fecha futura",
    STALE: "Vencida",
    AFTER_WINDOW: "Fuera de ventana"
  });

  const own = (object, key) =>
    Object.prototype.hasOwnProperty.call(object, key);

  const object = value =>
    value !== null && typeof value === "object" &&
    !Array.isArray(value);

  const label = (dictionary, value) =>
    own(dictionary, value) ? dictionary[value] : String(value);

  // Detenemos la proyección si incumple una condición del contrato RCA.
  function requireValue(condition) {
    if (!condition) throw new Error("INVALID_RCA_PRESENTATION");
  }

  // Indexamos registros mediante sus identificadores para resolver referencias del diagnóstico.
  function index(rows, key) {
    requireValue(Array.isArray(rows));

    const map = new Map();

    for (const row of rows) {
      requireValue(
        object(row) &&
        typeof row[key] === "string" &&
        row[key].length > 0 &&
        !map.has(row[key])
      );

      map.set(row[key], row);
    }

    return map;
  }

  // Resolvemos las referencias con los registros disponibles sin inventar evidencias.
  function references(ids, entries) {
    requireValue(
      Array.isArray(ids) &&
      new Set(ids).size === ids.length &&
      ids.every(id => entries.has(id))
    );
  }

  // Comprobamos los límites de autoridad declarados por el resultado RCA.
  function authority(value) {
    requireValue(
      object(value) &&
      value.network_mutations_authorized === false &&
      value.root_cause === null
    );
  }

  // Evaluamos la estructura y vigencia del resultado antes de presentarlo como diagnóstico.
  function project(body, elapsedMs = 0) {
    // La edad adicional utiliza tiempo monotónico, no el reloj local.
    requireValue(Number.isFinite(elapsedMs) && elapsedMs >= 0);

    authority(body);

    requireValue(
      body.schema === "NETLAB360_S08_RCA_RESPONSE_V1" &&
      body.mode === "READ_ONLY_ADVISORY" &&
      body.authorization_evidence === false &&
      body.ground_truth === "UNKNOWN" &&
      body.infrastructure_state === "UNKNOWN" &&
      body.confirmed_incidents === 0 &&
      own(statuses, body.status) &&
      Number.isFinite(Date.parse(body.checked_at_utc))
    );

    requireValue(
      body.transport === (
        ["RECENT_WINDOW", "HISTORICAL",
          "ABSTAIN_WINDOW", "FUTURE"].includes(body.status)
          ? "OK" : body.status
      )
    );

    requireValue(
      body.usable_as_current ===
        (body.status === "RECENT_WINDOW")
    );

    const empty = {
      status: body.status,
      statusLabel: statuses[body.status],
      checkedAt: body.checked_at_utc,
      snapshot: null,
      current: false,
      evidence: [],
      hypotheses: [],
      candidates: [],
      gaps: [],
      groups: [],
      pairs: [],
      sourceRows: []
    };

    if (["INVALID", "NOT_STARTED",
         "UNAVAILABLE", "FUTURE"].includes(body.status)) {

      requireValue(
        body.snapshot === null &&
        body.current_diagnosis === null
      );

      return empty;
    }

    const snapshot = body.snapshot;

    authority(snapshot);

    requireValue(
      snapshot.schema === "NETLAB360_S08_RCA_SNAPSHOT_V1" &&
      snapshot.authorization_evidence === false &&
      snapshot.ground_truth === "UNKNOWN" &&
      snapshot.confirmed_incidents === 0 &&
      Number.isFinite(Date.parse(snapshot.evaluated_at_utc)) &&
      object(body.freshness) &&
      body.freshness.status === body.status &&
      body.freshness.usable_as_current === body.usable_as_current
    );

    const events = index(snapshot.batch.events, "event_id");
    const evidence = index(snapshot.correlation.evidence, "event_id");
    const freshness = index(body.freshness.rows, "event_id");

    const windowRows = index(snapshot.window.rows, "event_id");

    requireValue(
      events.size === 58 &&
      evidence.size === events.size &&
      freshness.size === events.size &&
      windowRows.size === events.size
    );

    const counts = {};
    const projected = [];

    let expired = false;

    for (const [id, observation] of evidence) {
      const event = events.get(id);
      const row = freshness.get(id);
      const original = windowRows.get(id);

      requireValue(
        event && row && original &&
        own(limits, event.source) &&
        observation.source === event.source &&
        observation.resource_id === event.resource_id &&
        observation.subject === event.subject &&
        observation.eligibility === original.eligibility &&
        original.eligibility === row.eligibility_at_window &&
        own(eligibility, row.eligibility_at_window) &&
        own(eligibility, row.eligibility_at_read)
      );

      counts[event.source] = (counts[event.source] || 0) + 1;

      let current = row.eligibility_at_read;

      let age = row.age_seconds;

      if (current === "ELIGIBLE") {
        requireValue(
          Number.isFinite(age) &&
          age >= 0 &&
          age <= limits[event.source]
        );

        age += elapsedMs / 1000;

        if (age > limits[event.source]) current = "STALE";
      }

      if (
        row.eligibility_at_window === "ELIGIBLE" &&
        current !== "ELIGIBLE"
      ) expired = true;

      projected.push({
        ...observation,
        event,
        original: row.eligibility_at_window,
        current,
        age
      });
    }

    requireValue(
      Object.entries(inventory).every(
        ([source, total]) => counts[source] === total
      )
    );

    const groups = index(snapshot.correlation.groups, "context_id");
    const pairs = index(snapshot.correlation.pairs, "pair_id");

    requireValue(
      groups.size === 18 &&
      pairs.size <= 1653 &&
      snapshot.context.groups.length === groups.size
    );

    for (const pair of pairs.values()) {
      references(pair.event_ids, evidence);

      requireValue(
        pair.event_ids.length === 2 &&
        Number.isFinite(pair.gap_seconds) &&
        pair.gap_seconds >= 0 &&
        pair.gap_seconds <= 10 &&
        own(dependence, pair.dependence)
      );
    }

    for (const group of groups.values()) {
      references(group.event_ids, evidence);
      references(group.pair_ids, pairs);

      requireValue(
        group.pair_ids.every(id =>
          pairs.get(id).event_ids.every(
            event => group.event_ids.includes(event)
          )
        )
      );
    }

    authority(snapshot.diagnosis);

    requireValue(
      own(diagnoses, snapshot.diagnosis.status) &&
      snapshot.diagnosis.confirmed_incidents === 0 &&
      Array.isArray(snapshot.diagnosis.hypotheses) &&
      Array.isArray(snapshot.diagnosis.coverage_gaps) &&
      Array.isArray(snapshot.candidate_incidents)
    );

    for (const hypothesis of snapshot.diagnosis.hypotheses) {
      authority(hypothesis);

      requireValue(
        hypothesis.confirmed === false &&
        hypothesis.status === "HYPOTHESIS" &&
        own(uncertainty, hypothesis.uncertainty)
      );

      for (const key of [
        "anchor_event_ids", "support_event_ids",
        "against_event_ids", "unknown_event_ids"
      ]) references(hypothesis[key], evidence);
    }

    for (const candidate of snapshot.candidate_incidents) {
      authority(candidate);

      requireValue(
        candidate.confirmed === false &&
        candidate.status === "CANDIDATE" &&
        candidate.ground_truth === "UNKNOWN"
      );

      references(candidate.evidence_event_ids, evidence);
    }

    for (const gap of snapshot.diagnosis.coverage_gaps) {
      references(gap.event_ids, evidence);
    }

    requireValue(
      body.status === "RECENT_WINDOW"
        ? object(body.current_diagnosis) &&
          body.current_diagnosis.status === snapshot.diagnosis.status
        : body.current_diagnosis === null
    );

    let status = body.status;

    if (
      status === "RECENT_WINDOW" &&
      (expired || !projected.some(row => row.current === "ELIGIBLE"))
    ) status = "HISTORICAL";

    const sourceRows = Object.keys(inventory).map(source => ({
      source,
      name: sources[source],
      total: counts[source],
      original: projected.filter(
        row => row.source === source &&
          row.original === "ELIGIBLE"
      ).length,
      current: projected.filter(
        row => row.source === source &&
          row.current === "ELIGIBLE"
      ).length,
      transport: snapshot.batch.sources[source],
      provenance: snapshot.provenance[source]
    }));

    return {
      ...empty,
      status,
      statusLabel: statuses[status],
      current: status === "RECENT_WINDOW",
      snapshot,
      evidence: projected,
      hypotheses: snapshot.diagnosis.hypotheses,
      candidates: snapshot.candidate_incidents,
      gaps: snapshot.diagnosis.coverage_gaps,
      groups: Array.from(groups.values()),
      pairs: Array.from(pairs.values()),
      sourceRows
    };
  }

  // Crear contenido mediante nodos de texto; nunca interpretar HTML recibido.
  function node(tag, text, className) {
    const element = document.createElement(tag);

    if (text !== undefined) element.textContent = String(text);
    if (className) element.className = className;

    return element;
  }

  function disclosure(title, key, content) {
    const element = node("details", undefined, "rca-disclosure");

    element.dataset.rcaKey = key;

    element.append(node("summary", title), content);

    return element;
  }

  // Cada tabla RCA tiene columnas propias y no hereda
  // las dimensiones de las tablas de supervisión WAN/LAN.
  function table(kind, headers, rows) {
    const wrapper = node("div", undefined, "dashboard-table-wrap rca-table-wrap");
    const element = node("table", undefined, "rca-table");

    element.dataset.rcaTable = kind;

    wrapper.setAttribute("role", "region");
    wrapper.setAttribute("aria-label", {
      sources: "Fuentes y procedencia",
      evidence: "Evidencias del corte",
      pairs: "Pares de evidencias correlacionadas"
    }[kind]);
    wrapper.setAttribute("tabindex", "0");
    const head = node("thead");
    const heading = node("tr");

    for (const title of headers) {
      const column = node("th", title);
      column.setAttribute("scope", "col");
      heading.append(column);
    }

    head.append(heading);

    const body = node("tbody");

    for (const values of rows) {
      const tr = node("tr");

      for (const value of values) {
        const cell = object(value)
          ? node("td", value.text ?? "—")
          : node("td", value ?? "—");

        if (object(value) && value.title !== undefined) {
          cell.setAttribute("title", String(value.title));
        }

        tr.append(cell);
      }

      body.append(tr);
    }

    element.append(head, body);
    wrapper.append(element);

    return wrapper;
  }

  // Construimos la representación de un indicador con su etiqueta y valor.
  function metric(title, value) {
    const element = node("div", undefined, "rca-metric");

    element.append(
      node("span", title),
      node("strong", value)
    );

    return element;
  }

  // Traducciones de presentación: conservamos el código del contrato.
  const natureLabels = Object.freeze({
    ADMINISTRATIVE: "Administrativa",
    OPERATIONAL: "Operacional",
    INFERENCE: "Inferencial",
    ACQUISITION: "Adquisición",
    CONTROL_PLANE: "Plano de control",
    EXISTENCE: "Existencia",
    SERVICE: "Servicio",
    UNUSABLE: "No utilizable"
  });

  const contextLabels = Object.freeze({
    DATA_SOURCE: "Adquisición de fuentes",
    SITE: "Sede",
    WAN_LINK: "Enlace WAN",
    FIB_SELECTION: "Selección de ruta FIB",
    ICMP_INFERENCE: "Inferencia ICMP",
    HTTP_SERVICE: "Servicio HTTP",
    CONTROL_PLANE: "Plano de control"
  });

  const transportLabels = Object.freeze({
    HTTP_OK: "HTTP disponible",
    LOCAL_READ: "Lectura local",
    OK: "Disponible",
    INVALID: "Inválido",
    UNAVAILABLE: "No disponible",
    NOT_STARTED: "Sin publicación"
  });

  const classificationLabels = Object.freeze({
    ADMIN_UP: "Administrativamente activo",
    ADMIN_DOWN: "Administrativamente inactivo",
    ADMIN_UNKNOWN: "Estado administrativo desconocido",
    OSPF_FULL: "Adyacencia OSPF completa",
    OSPF_NON_FULL: "Adyacencia OSPF no completa",
    FIB_PRIMARY: "Ruta principal seleccionada",
    FIB_BACKUP: "Ruta de respaldo seleccionada",
    LACP_FULL: "Agregación completa",
    LACP_REDUCED: "Agregación reducida",
    LACP_DOWN: "Agregación inactiva",
    SDN_CONNECTED: "Controlador conectado",
    SDN_DISCONNECTED: "Controlador desconectado",
    HTTP_PRIMARY: "Backend principal",
    HTTP_BACKUP: "Backend de respaldo",
    HTTP_OFFLINE: "Servicio no disponible",
    HTTP_UNKNOWN: "Estado HTTP desconocido",
    ICMP_NORMAL: "Inferencia normal",
    ICMP_DEGRADED: "Indicación de degradación",
    ICMP_UNKNOWN: "Consenso no determinado",
    SCRAPE_UP: "Exporter disponible",
    SCRAPE_DOWN: "Exporter no disponible",
    COLLECTOR_UP: "Colector disponible",
    COLLECTOR_DOWN: "Colector no disponible",
    ROUTER_RUNNING: "Router en ejecución",
    ROUTER_STOPPED: "Router detenido",
    TOPOLOGY_ACTIVE: "Topología activa",
    INCONSISTENT: "Evidencia inconsistente",
    UNAVAILABLE: "Evidencia no disponible"
  });

  // Aplicamos la traducción visible sin alterar el identificador del contrato.
  function translated(dictionary, value) {
    return {
      text: label(dictionary, value),
      title: value
    };
  }

  // Organizamos el resultado RCA con sus fuentes, hipótesis, evidencias y límites.
  function render(root,view,formatDate,
    commit=(target,...children)=>target.replaceChildren(...children)) {
    const content = node("div", undefined, "rca-content");

    const status = node("p", view.statusLabel, "rca-status");

    status.dataset.state = view.current ? "ok" : "unknown";

    content.append(
      status,
      node(
        "p",
        "Consulta: " + formatDate(view.checkedAt),
        "muted"
      )
    );

    if (!view.snapshot) {
      content.append(node(
        "p",
        "Sin resultado RCA utilizable. No se determina el estado de la infraestructura.",
        "rca-limitation"
      ));

      commit(root,content);

      return;
    }

    const s = view.snapshot;

    const eligible = view.evidence.filter(
      row => row.original === "ELIGIBLE"
    ).length;

    const eligibleNow = view.evidence.filter(
      row => row.current === "ELIGIBLE"
    ).length;

    const metrics = node("div", undefined, "rca-metrics");

    for (const [title, value] of [
      ["Elegibles al corte", eligible + " / " + view.evidence.length],
      ["Contextos", view.groups.length],
      ["Pares correlacionados", view.pairs.length],
      ["Hipótesis del corte", view.hypotheses.length],
      ["Incidentes candidatos", view.candidates.length],
      ["Brechas de cobertura", view.gaps.length]
    ]) metrics.append(metric(title, value));

    content.append(
      node("p", "Corte: " + formatDate(s.evaluated_at_utc), "muted"),
      metrics,
      node(
        "p",
        "Señales elegibles al momento de presentación: " +
        eligibleNow + " / " + view.evidence.length,
        "muted"
      ),
      node(
        "h3",
        (view.current ? "" : "Resultado del corte histórico: ") +
        diagnoses[s.diagnosis.status]
      ),
      node(
        "p",
        "La correlación no demuestra causalidad. " +
        "No se confirma una causa raíz ni un incidente. " +
        "Ninguna observación autoriza cambios de red.",
        "rca-limitation"
      )
    );

    if (!view.current) {
      content.append(node(
        "p",
        "Las observaciones siguientes pertenecen al corte conservado. " +
        "No representan un diagnóstico actual.",
        "rca-limitation"
      ));
    }

    const evidenceIds = new Map(
      view.evidence.map((row, i) => [
        row.event_id,
        "E" + String(i + 1).padStart(2, "0")
      ])
    );

    const byId = new Map(
      view.evidence.map(row => [row.event_id, row])
    );

    // Las referencias compactas son locales al corte mostrado.
    // El UUID completo permanece visible en la tabla de evidencias.
    const reference = id => ({
      text: evidenceIds.get(id) + " · " + byId.get(id).resource_id,
      title: id
    });

    const refs = ids =>
      ids.length
        ? ids.map(id => evidenceIds.get(id)).join(" · ")
        : "Ninguna";

    content.append(node(
      "p",
      "Las referencias E01, E02 y siguientes corresponden al corte mostrado. " +
      "El UUID completo identifica cada observación en la tabla de evidencias.",
      "rca-reference-note muted"
    ));

    content.append(disclosure(
      "Fuentes y procedencia",
      "sources",
      table(
        "sources",
        ["Fuente", "Transporte", "Al corte", "Al presentar", "Procedencia"],
        view.sourceRows.map(row => [
          row.name,
          translated(transportLabels, row.transport),
          row.original + " / " + row.total,
          row.current + " / " + row.total,
          row.provenance
        ])
      )
    ));

    content.append(disclosure(
      "Evidencias — " + view.evidence.length,
      "evidence",
      table(
        "evidence",
        [
          "Referencia", "UUID completo", "Fuente", "Recurso", "Fecha y hora",
          "Naturaleza", "Clasificación del corte",
          "Vigencia al corte", "Vigencia al presentar"
        ],
        view.evidence.map(row => [
          evidenceIds.get(row.event_id),
          row.event_id,
          label(sources, row.source),
          row.resource_id,
          row.observed_at_utc
            ? formatDate(row.observed_at_utc) : "—",
          translated(natureLabels, row.nature),
          translated(classificationLabels, row.classification),
          label(eligibility, row.original),
          label(eligibility, row.current)
        ])
      )
    ));

    const contexts = node("div");

    const pairIndex = new Map(
      view.pairs.map(pair => [pair.pair_id, pair])
    );

    for (const group of view.groups) {
      const details = node("div");

      details.append(
        node(
          "p",
          label(contextLabels, group.kind) + " · " + group.kind,
          "rca-context-kind muted"
        ),
        node("p", "Evidencias: " + refs(group.event_ids))
      );

      if (group.pair_ids.length) {
        details.append(table(
          "pairs",
          ["Evidencia A", "Evidencia B", "Separación (s)", "Dependencia"],
          group.pair_ids.map(id => {
            const pair = pairIndex.get(id);

            return [
              reference(pair.event_ids[0]),
              reference(pair.event_ids[1]),
              {
                text: pair.gap_seconds.toFixed(6),
                title: String(pair.gap_seconds)
              },
              dependence[pair.dependence]
            ];
          })
        ));
      } else {
        details.append(node("p", "Sin pares elegibles en este contexto."));
      }

      contexts.append(disclosure(
        group.context_id + " · " + group.pair_ids.length + " pares",
        "context-" + group.context_id,
        details
      ));
    }

    content.append(disclosure(
      "Contextos y correlaciones — " + view.groups.length +
        " contextos / " + view.pairs.length + " pares únicos",
      "contexts",
      contexts
    ));

    const hypotheses = node("div");

    if (!view.hypotheses.length) {
      hypotheses.append(node(
        "p",
        "No se formularon hipótesis en esta ventana."
      ));
    }

    for (const hypothesis of view.hypotheses) {
      const card = node("article", undefined, "rca-item");

      card.append(
        node("h3", hypothesis.explanation),
        node("p", "Contexto: " + hypothesis.context_id),
        node(
          "p",
          "Incertidumbre: " + uncertainty[hypothesis.uncertainty] +
          " · No confirmada"
        ),
        node("p", "Regla: " + hypothesis.rule, "muted"),
        node("p", "Limitación: " + hypothesis.limitation),
        node("p", "Evidencias principales: " + refs(hypothesis.anchor_event_ids)),
        node("p", "Evidencias favorables: " + refs(hypothesis.support_event_ids)),
        node("p", "Evidencias contrarias: " + refs(hypothesis.against_event_ids)),
        node("p", "Evidencias desconocidas: " + refs(hypothesis.unknown_event_ids))
      );

      hypotheses.append(card);
    }

    content.append(disclosure(
      "Hipótesis y limitaciones — " + view.hypotheses.length,
      "hypotheses",
      hypotheses
    ));

    const candidates = node("div");

    if (!view.candidates.length) {
      candidates.append(node(
        "p", "No se proyectaron incidentes candidatos en el corte."
      ));
    }

    for (const candidate of view.candidates) {
      const card = node("article", undefined, "rca-item");

      card.append(
        node("h3", candidate.resource_id),
        node("p", "Candidato no confirmado"),
        node("p", "Fuente: " + label(sources, candidate.source)),
        node("p", "Motivo: " + candidate.reason),
        node("p", "Evidencias: " + refs(candidate.evidence_event_ids))
      );

      candidates.append(card);
    }

    content.append(disclosure(
      "Incidentes candidatos — " + view.candidates.length,
      "candidates",
      candidates
    ));

    const gaps = node("div");

    if (!view.gaps.length) {
      gaps.append(node(
        "p",
        "No se identificaron brechas en el alcance de esta ventana."
      ));
    }

    for (const gap of view.gaps) {
      gaps.append(node(
        "p", gap.context_id + ": " + refs(gap.event_ids)
      ));
    }

    content.append(disclosure(
      "Brechas de cobertura — " + view.gaps.length,
      "gaps",
      gaps
    ));

    commit(root,content);
  }

  // Una consulta por actualización global; sin temporizador propio.
  function createController(options) {
    const {
      read, allowed, clock, present, notice, erase, unauthorized
    } = options;

    let epoch = 0;
    let busy = false;
    let response = null;
    let started = 0;
    let signature = "";

    function clear(message = "Sin diagnóstico autenticado.") {
      epoch++;
      busy = false;
      response = null;
      started = 0;
      signature = "";
      erase();
      notice(message);
    }

    // Reevaluamos la vigencia del diagnóstico mostrado sin iniciar adquisiciones.
    function tick() {
      if (!allowed()) {
        if (response !== null || busy) clear();
        return;
      }

      if (response === null) return;

      const view = project(
        response, Math.max(0, clock() - started)
      );

      // Repintar solo cuando cambie el corte o su elegibilidad.
      const next = JSON.stringify([
        view.status,
        view.snapshot?.evaluated_at_utc ?? null,
        view.evidence.map(row => [row.event_id, row.current])
      ]);

      if (next !== signature) {
        present(view);
        signature = next;
      }
    }

    // Adquirimos un nuevo resultado y descartamos respuestas de una vista invalidada.
    async function refresh() {
      if (!allowed() || busy) return;

      const generation = epoch;
      const requestedAt = clock();

      busy = true;
      notice("Consultando diagnóstico operacional…");

      try {
        const result = await read();

        if (generation !== epoch) return;

        if (!allowed()) {
          clear();
          return;
        }

        if (result.status === 401 || result.status === 403) {
          clear("La consulta requiere una sesión válida.");
          unauthorized();
          return;
        }

        if (result.status === 429) {
          notice("Consulta RCA ocupada. Se conserva el corte anterior.");
          tick();
          return;
        }

        if (result.status !== 200) {
          clear("Consulta RCA no disponible.");
          return;
        }

        // Validar antes de conservar cualquier contenido de la respuesta.
        project(result.data, Math.max(0, clock() - requestedAt));

        response = result.data;
        started = requestedAt;

        tick();

        notice("Respuesta RCA recibida y validada.");

      } catch {
        if (generation === epoch) {
          clear("No se pudo validar la consulta RCA.");
        }
      } finally {
        if (generation === epoch) busy = false;
      }
    }

    return Object.freeze({refresh, tick, clear});
  }

  global.NetlabRca = Object.freeze({
    project,
    render,
    createController
  });

})(globalThis);
