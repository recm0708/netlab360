/* Presentación asesora: no adquiere fuentes ni ejecuta procedimientos. */
(function (global) {
  "use strict";

  const labels = Object.freeze({
    RECENT_WINDOW:"Ventana reciente",
    HISTORICAL:"Corte histórico",
    ABSTAIN_WINDOW:"Abstención por ventana temporal",
    FUTURE:"Fecha futura",
    NOT_STARTED:"Sin publicación",
    INVALID:"Resultado inválido",
    UNAVAILABLE:"No disponible",
    CUT_MISMATCH:"Pendiente de evaluación del mismo corte",
    NO_RCA:"Sin corte RCA disponible",

    MET:"Cumple",
    NOT_MET:"No cumple",
    UNKNOWN:"Desconocido",
    NOT_MEASURED:"No medida",

    COMPLIANT:"Conforme",
    NON_COMPLIANT:"No conforme",

    NO_INTERVENTION:"Sin intervención recomendada",
    REVIEW_HYPOTHESES_NO_CHANGE:"Revisar hipótesis sin cambios",
    COLLECT_MISSING_EVIDENCE_NO_CHANGE:"Completar evidencias sin cambios",
    ABSTAIN_NO_CHANGE:"Abstenerse de recomendar cambios",

    NO_CANDIDATE:"Sin candidatos identificados",
    NO_CANDIDATE_WITH_GAPS:"Sin candidatos; existen brechas",
    HYPOTHESES:"Hipótesis identificadas",
    HYPOTHESES_WITH_GAPS:"Hipótesis con brechas",

    SCOPED:"Alcance delimitado",
    LIMITED:"Evidencia limitada",
    AMBIGUOUS:"Evidencia ambigua",

    INVESTIGATE_NO_CHANGE:"Investigar sin cambios",
    ESCALATE_NO_CHANGE:"Escalar sin cambios",

    FRESH_EVIDENCE:"Evidencia vigente",
    OWNERSHIP_VERIFIED:"Identidad verificada",
    MANAGEMENT_PROTECTED:"Gestión protegida",
    SOT_VALIDATED:"SoT validado",
    RFC_APPROVED:"RFC aprobada",
    EXCLUSIVE_LOCK:"Bloqueo exclusivo",
    WATCHDOG_READY:"Watchdog preparado",
    ROLLBACK_VERIFIED:"Reversión verificada",
    INFERENCE_SCOPE_VERIFIED:"Alcance inferencial verificado",

    UNCONFIRMED_INFERENCE:"Inferencia no confirmada",
    OBSERVED_SCOPED_DEVIATION:"Desviación observada"
  });

  const dimensions = Object.freeze([
    ["configuration_compliance","Configuración OSPF"],
    ["preferred_route_intent","Preferencia de rutas"],
    ["ospf_adjacency_intent","Adyacencias OSPF"],
    ["http_observed_availability","Disponibilidad HTTP observada"],
    ["end_to_end_availability","Disponibilidad extremo a extremo"]
  ]);

  const label = value => labels[value] || value || "—";

  // Rechazamos proyecciones que incumplen el contrato de diagnóstico.
  function ensure(condition) {
    if (!condition) throw Error("AIOPS_CONTRACT");
  }

  // Evaluamos estructura, vigencia y límites de autoridad antes de presentar un corte AIOps.
  function project(data, elapsed) {
    /* El tiempo se mide desde el inicio de la solicitud,
       no desde el momento en que llegó la respuesta. */

    ensure(data?.schema === "NETLAB360_S08_AIOPS_RESPONSE_V1");
    ensure(data.mode === "READ_ONLY_ADVISORY");

    ensure(data.network_mutations_authorized === false);
    ensure(data.authorization_evidence === false);
    ensure(data.approval_granted === false);
    ensure(data.root_cause === null);
    ensure(data.confirmed_incidents === 0);

    for (const [value,max] of [
      [data.valid_for_ms,60000],
      [data.intent_valid_for_ms,30000]
    ]) {
      ensure(Number.isSafeInteger(value) && value >= 0 && value <= max);
    }

    const actions = Object.values(data.catalog?.actions || {});

    ensure(actions.length === 11);
    ensure(data.catalog.network_mutations_authorized === false);
    ensure(actions.every(x => x.execution_authorized === false));
    ensure(actions.filter(x => x.mutation === false).length === 10);
    ensure(actions.filter(x => x.mutation === true).length === 1);

    if (data.cut !== null) {
      ensure(data.cut.network_mutations_authorized === false);

      for (const key of [
        "hypotheses","candidates","coverage_gaps","evidence"
      ]) ensure(Array.isArray(data.cut[key]));

      ensure(data.cut.candidates.every(x =>
        x.confirmed === false &&
        x.network_mutations_authorized === false
      ));

      ensure(data.cut.hypotheses.every(x =>
        x.confirmed === false &&
        x.network_mutations_authorized === false
      ));

      const advice = data.cut.recommendations;

      ensure(advice.approval_granted === false);
      ensure(advice.network_mutations_authorized === false);
      ensure(advice.requires_fresh_evidence === true);
      ensure(Array.isArray(advice.recommendations));
    }

    if (data.intent !== null) {
      ensure(data.cut !== null);
      ensure(data.intent.rca_cut_utc === data.cut.evaluated_at_utc);
      ensure(data.intent.network_mutations_authorized === false);

      const evaluation = data.intent.evaluation;

      ensure(evaluation.network_mutations_authorized === false);
      ensure(evaluation.root_cause === null);
      ensure(evaluation.temporally_aligned === true);
      ensure(Array.isArray(evaluation.cost_rows));
      ensure(evaluation.cost_rows.length === 8);
      ensure(evaluation.end_to_end_availability === "NOT_MEASURED");
    }

    const age = Math.max(0,elapsed);

    const status =
      data.status === "RECENT_WINDOW" &&
      age >= data.valid_for_ms
        ? "HISTORICAL" : data.status;

    let intentStatus = data.intent_status;

    if (
      intentStatus === "RECENT_WINDOW" &&
      (age >= data.intent_valid_for_ms || status !== "RECENT_WINDOW")
    ) intentStatus = "HISTORICAL";

    return {
      ...data,
      status,
      intent_status:intentStatus
    };
  }

  // Construimos nodos con texto controlado en lugar de interpretar HTML de las fuentes.
  function node(tag, text, className) {
    const element = document.createElement(tag);

    if (text !== undefined) element.textContent = String(text);

    if (className) element.className = className;

    return element;
  }

  // Agrupamos la información del diagnóstico en secciones de lectura independientes.
  function section(title) {
    const result = node("section",undefined,"panel aiops-section");
    result.dataset.refreshKey=title;
    result.append(node("h2",title));
    return result;
  }

  // Organizamos encabezados y filas del diagnóstico sin perder la identidad de la tabla.
  function table(key, headers, rows) {
    const wrapper = node(
      "div",undefined,"dashboard-table-wrap aiops-table-wrap"
    );

    wrapper.id = "aiops-table-" + key;
    wrapper.tabIndex = 0;
    wrapper.setAttribute("role","region");
    wrapper.setAttribute("aria-label",key);

    const element = node("table",undefined,"aiops-table");
    const head = node("thead");
    const header = node("tr");

    for (const text of headers) header.append(node("th",text));

    head.append(header);

    const body = node("tbody");

    for (const values of rows) {
      const row = node("tr");

      for (const value of values) {
        row.append(node("td",value ?? "—"));
      }

      body.append(row);
    }

    element.append(head,body);
    wrapper.append(element);

    return wrapper;
  }

  // Presentamos detalles bajo demanda para mantener legible la vista principal.
  function disclosure(key, title, content) {
    const element = node("details",undefined,"aiops-disclosure");

    // Reutilizamos las claves estables del mecanismo global.
    element.dataset.rcaKey = "aiops-" + key;

    element.append(node("summary",title),content);

    return element;
  }

  function metric(title,value) {
    const card = node("section",undefined,"panel aiops-metric");
    card.dataset.refreshKey=title;
    card.append(node("h2",title),node("p",value,"metric"));
    return card;
  }

  const documentNames = Object.freeze({
    ARCH:"Arquitectura y red de gestión",
    COST:"Auditoría de costos OSPF",
    HA:"Alta disponibilidad HTTP",
    IA:"Validación y alcance de la inferencia",
    INVENTORY:"Inventario de enlaces WAN",
    LACP:"Agregación de enlaces",
    POLICY:"Política de autorización",
    SCOPE:"Alcance y limitaciones de evidencia",
    SDN:"Control de red mediante SDN",
    TELEMETRY:"Adquisición de telemetría",
    WAN:"Enrutamiento y redundancia WAN"
  });

  const documentSummaries = Object.freeze({
    ARCH:"La red administrativa permanece separada de los segmentos experimentales.",
    COST:"Comparamos los ocho costos WAN explícitos con el perfil deseado. Los costos ausentes o no verificables permanecen desconocidos.",
    HA:"El servicio dispone de instancias principal y alternativa. La observación HTTP no implica una intervención sobre el backend.",
    IA:"La inferencia utiliza modelos congelados y ensayos controlados. Su validez se limita al alcance experimental documentado.",
    INVENTORY:"Inventario de cuatro enlaces WAN, con subredes y costos principales y de respaldo.",
    LACP:"Los enlaces agregados pertenecen a las redes de servicio y no reemplazan el enrutamiento WAN.",
    POLICY:"Las recomendaciones no conceden autoridad de cambio. Se requieren políticas, aprobación, ejecución controlada y reversión verificada.",
    SCOPE:"Las fuentes pueden compartir dependencias. Una coincidencia temporal no demuestra causalidad ni conectividad extremo a extremo.",
    SDN:"Faucet controla las reglas de conmutación y FRRouting conserva su función de encaminamiento.",
    TELEMETRY:"La observación utiliza el exporter, Prometheus y el NOC para los recursos documentados.",
    WAN:"OSPF mantiene adyacencias entre las sedes y preferencias por los enlaces principales."
  });

  const sourceNames = Object.freeze({
    IA_S06:"Inferencia ICMP",
    NOC_S05:"NOC",
    PROMETHEUS_S04:"Prometheus",
    FRR_S02:"FRRouting"
  });

  // Traducimos identificadores documentales a nombres reconocibles sin alterar su referencia.
  function documentName(id) {
    return documentNames[id] || id;
  }

  // Mostramos el nombre del procedimiento asociado a su identificador original.
  function procedureName(id,row) {
    if(id==="S07_AUDIT_OSPF_COST_V1")
      return "Comparar costos OSPF con el estado deseado";

    if(id==="S07_RESTORE_OSPF_COST_V1")
      return "Restauración controlada de costos OSPF";

    return row.description;
  }

  // Representación segura: nunca interpretar contenido documental
  // como HTML ejecutable ni como instrucciones del sistema.
  function inlineDocument(value) {
    const span=node("span");

    const parts=String(value).split(/(\*\*[^*]+\*\*|`[^`]+`)/g);

    for(const part of parts) {
      if(part.startsWith("**")&&part.endsWith("**"))
        span.append(node("strong",part.slice(2,-2)));
      else if(part.startsWith("`")&&part.endsWith("`"))
        span.append(node("code",part.slice(1,-1)));
      else
        span.append(document.createTextNode(part));
    }

    return span;
  }

  // Preparamos el extracto de evidencia asociado al registro, manteniendo su procedencia.
  function excerpt(row) {
    const content=node("div",undefined,"aiops-excerpt");

    if(row.path.endsWith(".yaml")||row.path.endsWith(".yml")) {
      content.append(node("pre",row.excerpt));
      return content;
    }

    const lines=String(row.excerpt).split(/\r?\n/);

    for(let index=0;index<lines.length;) {
      const line=lines[index];

      if(!line.trim()) {
        index++;
        continue;
      }

      if(line.startsWith("|")) {
        const rows=[];

        while(index<lines.length&&lines[index].startsWith("|")) {
          const cells=lines[index].trim().slice(1,-1)
            .split("|").map(cell=>cell.trim());

          if(!cells.every(cell=>/^:?-+:?$/.test(cell)))
            rows.push(cells);

          index++;
        }

        const uniform=rows.length>1&&
          rows.every(cells=>cells.length===rows[0].length);

        if(uniform) {
          const wrapper=node("div",undefined,"dashboard-table-wrap");
          const element=node("table",undefined,"aiops-document-table");
          const head=node("thead"),body=node("tbody");
          const header=node("tr");

          for(const value of rows[0]) {
            const th=node("th");
            th.append(inlineDocument(value));
            header.append(th);
          }

          head.append(header);

          for(const values of rows.slice(1)) {
            const tr=node("tr");
            for(const value of values) {
              const td=node("td");
              td.append(inlineDocument(value));
              tr.append(td);
            }
            body.append(tr);
          }

          element.append(head,body);
          wrapper.append(element);
          content.append(wrapper);

        } else {

          const paragraph=node("p");
          paragraph.append(inlineDocument(rows.map(r=>r.join(" · ")).join(" · ")));
          content.append(paragraph);
        }

        continue;
      }

      if(/^#{1,6} /.test(line)) {
        content.append(node("strong",line.replace(/^#+ /,"")));
      } else {
        const paragraph=node("p");
        paragraph.append(inlineDocument(line));
        content.append(paragraph);
      }

      index++;
    }

    return content;
  }

  // Representamos referencias documentales según el alcance de la sección.
  function references(rows,scope="general") {
    const content=node("div");

    for(const row of rows) {
      const item=node("article",undefined,"aiops-reference");

      item.dataset.refreshKey=scope+"-"+row.id;

      const original=node("div");

      original.append(
        excerpt(row),
        node("p",
          row.path+" · Líneas "+
          row.line_start+"–"+row.line_end,
          "muted aiops-provenance"
        ),
        node("p","Identificador documental: "+row.id,"muted")
      );

      item.append(
        node("strong",documentName(row.id)),
        node("p",documentSummaries[row.id]||
          "Consultar el extracto documental."),
        disclosure(
          "source-"+scope+"-"+row.id,
          "Extracto original y procedencia",
          original
        )
      );

      content.append(item);
    }

    return content;
  }

  // Presentamos el diagnóstico validado, sus hipótesis y referencias sin conceder autoridad operacional.
  function render(root,view,formatDate,
    commit=(target,...children)=>target.replaceChildren(...children)) {
    const content = node("div",undefined,"aiops-content");
    const current = view.status === "RECENT_WINDOW";
    const cut = view.cut;

    const status = section("Estado de la consulta");

    status.append(node("p",label(view.status),"metric"));

    if (cut) {
      status.append(node(
        "p",
        "Corte RCA: " + formatDate(cut.evaluated_at_utc),
        "muted"
      ));
    }

    status.append(node(
      "p",
      current
        ? "Observaciones vigentes dentro de su alcance."
        : "No se dispone de un diagnóstico operacional vigente.",
      "muted"
    ));

    content.append(status);

    const metrics = node("div",undefined,"aiops-metrics");

    metrics.append(
      metric("Incidentes candidatos",
        current && cut ? cut.candidates.length : "—"),
      metric("Hipótesis",
        current && cut ? cut.hypotheses.length : "—"),
      metric("Recomendaciones",
        current && cut ? cut.recommendations.recommendations.length : "—")
    );

    content.append(metrics);

    const intentPanel = section(
      "Evaluación de intención (Intent Assurance)"
    );

    const intentCurrent=view.intent_status==="RECENT_WINDOW";
    const evaluation=view.intent?.evaluation;
    const statusLine=node("p",label(view.intent_status),"aiops-intent-state");

    statusLine.dataset.state=intentCurrent?"ok":"unknown";

    intentPanel.append(statusLine);

    intentPanel.append(node("p",
      "Corte de auditoría: "+(
        view.intent?formatDate(view.intent.evaluated_at_utc):"—"
      ),
      "muted"
    ));

    intentPanel.append(node("p",
      !evaluation
        ? "Esperando una auditoría correspondiente al mismo corte RCA."
        : intentCurrent
          ? "Evaluación vigente dentro del alcance observado."
          : "Evaluación histórica; no representa cumplimiento actual.",
      "muted aiops-intent-note"
    ));

    const dimensionTable=table(
      "dimensions",["Dimensión","Resultado"],
      dimensions.map(([key,title])=>[
        title,
        evaluation?label(evaluation[key]):"Sin datos"
      ])
    );

    for(const [index,row] of Array.from(
      dimensionTable.querySelectorAll("tbody tr")
    ).entries()) {

      const value=evaluation?.[dimensions[index][0]];

      row.lastElementChild.dataset.state=!intentCurrent
        ?"unknown"
        :value==="MET"?"ok"
        :value==="NOT_MET"?"fault":"unknown";
      // Conservamos el resultado de Intent y solo envolvemos su texto.
      if(typeof presentStateCell==="function")presentStateCell(row.lastElementChild);
    }

    intentPanel.append(dimensionTable);

    const costs=section("Auditoría de costos OSPF");

    const interfaces=[
      ["HQ","s1p"],["HQ","s1b"],
      ["HQ","s2p"],["HQ","s2b"],
      ["S1","s1p"],["S1","s1b"],
      ["S2","s2p"],["S2","s2b"]
    ];

    const measured=new Map(
      (evaluation?.cost_rows||[]).map(
        row=>[row.site+":"+row.interface,row]
      )
    );

    const rows=interfaces.map(([site,iface])=>{
      const row=measured.get(site+":"+iface);

      return [
        "R-"+site,iface,
        row?.expected??"—",
        row?.observed??"—",
        row?label(row.status):"Sin datos"
      ];
    });

    const costTable=table(
      "costs",
      ["Router","Interfaz","Esperado","Observado","Estado"],
      rows
    );

    for(const [index,row] of Array.from(
      costTable.querySelectorAll("tbody tr")
    ).entries()) {

      const [site,iface]=interfaces[index];

      row.dataset.refreshKey=site+":"+iface;

      const status=measured.get(site+":"+iface)?.status;

      row.lastElementChild.dataset.state=!intentCurrent
        ?"unknown"
        :status==="COMPLIANT"?"ok"
        :status==="NON_COMPLIANT"?"fault":"unknown";
      // Un costo no observado mantiene su estado desconocido.
      if(typeof presentStateCell==="function")presentStateCell(row.lastElementChild);
    }

    costs.append(costTable);
    intentPanel.append(costs);

    content.append(intentPanel);

    const findings = section("Incidentes e hipótesis");

    if (cut) {

      findings.append(node("p",label(cut.diagnosis)));

      if (!current) findings.append(node(
        "p","Resultados del corte conservado; no vigentes.","muted"
      ));

      const ids = new Map(
        cut.evidence.map(row => [
          row.event_id,
          row.resource_id + " · " + row.event_id
        ])
      );

      const describe = values => values.length
        ? values.map(id => ids.get(id) || id).join(" · ")
        : "Ninguna";

      const candidates = node("div");

      if (!cut.candidates.length) candidates.append(node(
        "p","No se identificaron candidatos en este corte."
      ));

      for (const row of cut.candidates) {

        const item = node("article",undefined,"aiops-reference");

        item.append(
          node("strong",row.resource_id),
          node("p",label(row.reason)),
          node("p","Candidato no confirmado."),
          node("p",describe(row.evidence_event_ids),"muted")
        );

        candidates.append(item);
      }

      const hypotheses = node("div");

      if (!cut.hypotheses.length) hypotheses.append(node(
        "p","No se identificaron hipótesis en este corte."
      ));

      for (const row of cut.hypotheses) {

        const item = node("article",undefined,"aiops-reference");

        item.append(
          node("strong",row.context_id),
          node("p",row.explanation),
          node("p","Incertidumbre: " + label(row.uncertainty)),
          node("p",row.limitation,"muted"),
          node("p","A favor: " + describe(row.support_event_ids)),
          node("p","En contra: " + describe(row.against_event_ids)),
          node("p","Desconocidas: " + describe(row.unknown_event_ids))
        );

        hypotheses.append(item);
      }

      findings.append(
        disclosure("candidates",
          "Incidentes candidatos · " + cut.candidates.length,
          candidates),
        disclosure("hypotheses",
          "Hipótesis · " + cut.hypotheses.length,
          hypotheses)
      );

      const gaps = node("div");

      for (const row of cut.coverage_gaps) {
        gaps.append(node("p",
          row.context_id + " · " + describe(row.event_ids)
        ));
      }

      if (!cut.coverage_gaps.length) gaps.append(node(
        "p","No se identificaron brechas en el alcance del corte."
      ));

      findings.append(disclosure(
        "gaps","Brechas de cobertura · " + cut.coverage_gaps.length,gaps
      ));

      findings.append(disclosure(
        "evidence","Evidencias del corte · " + cut.evidence.length,
        table("evidence",
          ["Recurso","Fuente","UUID","Fecha y hora"],
          [...cut.evidence].sort((a,b)=>
            a.source.localeCompare(b.source)||
            a.resource_id.localeCompare(b.resource_id)
          ).map(row => [
            row.resource_id,
            sourceNames[row.source]||row.source,
            row.event_id,
            row.observed_at_utc
              ? formatDate(row.observed_at_utc) : "—"
          ])
        )
      ));

    } else {
      findings.append(node("p","Sin evidencias disponibles para la consulta."));
    }

    content.append(findings);

    const advice = section("Recomendaciones operacionales");

    if (cut) {

      const recommendation = cut.recommendations;

      advice.append(node("p",label(recommendation.decision)));

      for (const row of recommendation.recommendations) {

        const item = node("article",undefined,"aiops-reference");

        item.append(
          node("strong",label(row.decision)),
          node("p","Hipótesis: " + row.hypothesis_id,"muted"),
          node("p","Incertidumbre: " + label(row.uncertainty))
        );

        for (const action of row.suggested_read_only_actions) {

          const spec = view.catalog.actions[action.action_id];

          item.append(node(
            "p",
            procedureName(action.action_id,spec) + " · " +
            JSON.stringify(action.arguments)
          ));
        }

        item.append(disclosure(
          "recommendation-" + row.hypothesis_id,
          "Referencias documentales",
          references(row.citations,"recommendation-"+row.hypothesis_id)
        ));

        advice.append(item);
      }

      if (!current) advice.append(node(
        "p",
        "Recomendaciones históricas. Requieren nueva evidencia vigente.",
        "muted"
      ));

      advice.append(disclosure(
        "policy","Referencias de la evaluación",
        references(recommendation.citations,"policy")
      ));

    } else {
      advice.append(node("p","Sin evaluación asesora disponible."));
    }

    advice.append(node(
      "p",
      "Ninguna recomendación autoriza cambios ni ejecuta procedimientos.",
      "muted"
    ));

    content.append(advice);

    const runbooks = section("Guías de actuación (runbooks)");

    for (const mutation of [false,true]) {

      const items = node("div");

      const actions = Object.entries(view.catalog.actions)
        .filter(([,row]) => row.mutation === mutation);

      for (const [id,row] of actions) {

        const item = node("div",undefined,"aiops-reference");

        item.dataset.refreshKey=id;

        const heading=node("strong",procedureName(id,row));
        heading.title=id;

        const technical=node("div");

        technical.append(
          node("p","Identificador: "+id,"muted"),
          node("p","Requisitos: "+
            row.requirements.map(label).join(" · ")),
          node("p","Referencias: "+
            row.references.map(documentName).join(" · "),"muted")
        );

        item.append(
          heading,
          node("p",
            mutation?"No ejecutable desde esta consola":
              "Consulta declarativa de solo lectura",
            "muted"
          ),
          disclosure("procedure-"+id,
            "Requisitos y referencias",technical)
        );

        items.append(item);
      }

      runbooks.append(disclosure(
        mutation ? "blocked" : "readonly",
        mutation
          ? "Procedimientos de cambio bloqueados · " + actions.length
          : "Procedimientos de lectura · " + actions.length,
        items
      ));
    }

    runbooks.append(disclosure(
      "documents","Referencias documentales",
      references(view.catalog.references,"catalog")
    ));

    content.append(runbooks);

    commit(root,content);
  }

  // Coordinamos la adquisición y el ciclo de vida del diagnóstico en la vista activa.
  function createController(options) {
    /* Compartimos el refresco global y no creamos un temporizador. */
    const {
      read,allowed,clock,present,notice,erase,unauthorized
    } = options;

    let epoch = 0;
    let busy = false;
    let data = null;
    let started = 0;
    let signature = "";

    function clear(message="Sin consulta autenticada.") {
      epoch++;
      busy = false;
      data = null;
      signature = "";
      erase();
      notice(message);
    }

    // Reevaluamos la vigencia local del último corte sin realizar otra adquisición.
    function tick() {
      if (!allowed()) {
        if (data !== null || busy) clear();
        return;
      }

      if (data === null) return;

      const view = project(data,clock()-started);

      const next = JSON.stringify([
        view.status,view.intent_status,
        view.cut?.evaluated_at_utc,
        view.intent?.evaluated_at_utc
      ]);

      if (next !== signature) {
        present(view);
        signature = next;
      }
    }

    // Solicitamos un nuevo corte y descartamos respuestas pertenecientes a una vista invalidada.
    async function refresh() {

      if (!allowed() || busy) return;

      const generation = epoch;
      const requestedAt = clock();

      busy = true;

      if(data===null)
        notice("Consultando evaluación asesora…");

      try {

        const response = await read();

        if (generation !== epoch) return;

        if (!allowed()) {
          clear();
          return;
        }

        if ([401,403].includes(response.status)) {
          clear("Se requiere una sesión válida.");
          unauthorized();
          return;
        }

        if (response.status === 429) {
          tick();
          notice("Consulta ocupada; se conserva el corte anterior.");
          return;
        }

        if (response.status !== 200) {
          clear("Consulta asesora no disponible.");
          return;
        }

        project(response.data,clock()-requestedAt);

        data = response.data;
        started = requestedAt;

        tick();

        notice("Respuesta asesora recibida y validada.");

      } catch {

        if (generation === epoch)
          clear("No se pudo validar la evaluación asesora.");

      } finally {

        if (generation === epoch) busy = false;

      }
    }

    return Object.freeze({refresh,tick,clear});
  }

  global.NetlabAiops = Object.freeze({
    project,render,createController
  });

})(globalThis);
