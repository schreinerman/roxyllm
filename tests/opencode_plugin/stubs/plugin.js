export const Plugin = {
  define(definition) {
    return definition;
  },
};

export const Model = {
  Info: {
    default(providerID, id) {
      return {
        id,
        modelID: id,
        providerID,
        name: id,
        capabilities: { tools: true, input: ["text"], output: ["text"] },
        variants: [],
        time: { released: 0 },
        cost: [],
        status: "active",
        enabled: true,
        limit: { context: 200000, output: 32000 },
      };
    },
  },
};

export const Provider = {
  Info: {
    empty(id) {
      return {
        id,
        name: id,
        activation: "auto",
      };
    },
  },
};
