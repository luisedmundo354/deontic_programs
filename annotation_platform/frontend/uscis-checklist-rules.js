// Alternatives combine independent routes. A negated premise needs explicit contrary evidence.
export function evaluateChecklist(evidenceStatuses, conclusions, outcomeElements) {
  const elementStatuses = {...evidenceStatuses};
  const routeStatuses = {};
  const oppositeStatuses = {supported: 'contradicted', contradicted: 'supported'};
  for (const {element_id: elementId, routes} of conclusions) {
    const statuses = Object.entries(routes).map(([routeId, premises]) => {
      const premiseStatuses = premises.map(premise => {
        const requiresContradiction = premise.startsWith('!');
        const status = elementStatuses[requiresContradiction ? premise.slice(1) : premise];
        return requiresContradiction ? oppositeStatuses[status] ?? status : status;
      });
      let routeStatus = 'insufficient_evidence';
      if (premiseStatuses.includes('contradicted')) routeStatus = 'contradicted';
      else if (premiseStatuses.every(status => status === 'supported')) routeStatus = 'supported';
      else if (premiseStatuses.includes('pending')) routeStatus = 'pending';
      routeStatuses[routeId] = routeStatus;
      return routeStatus;
    });
    if (statuses.includes('supported')) elementStatuses[elementId] = 'supported';
    else if (statuses.every(status => status === 'contradicted')) elementStatuses[elementId] = 'contradicted';
    else elementStatuses[elementId] = statuses.includes('pending') ? 'pending' : 'insufficient_evidence';
  }
  const supportedDispositions = Object.entries(outcomeElements)
    .filter(([, elementId]) => elementStatuses[elementId] === 'supported')
    .map(([disposition]) => disposition);
  return {elementStatuses, routeStatuses, supportedDispositions};
}
