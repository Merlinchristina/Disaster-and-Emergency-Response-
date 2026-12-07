export type BasemapId = "road" | "satellite";

export interface BasemapProvider {
  id: BasemapId;
  label: string;
  url: string;
  attribution: string;
  maxZoom: number;
}

export const BASEMAPS: Record<BasemapId, BasemapProvider> = {
  road: {
    id: "road",
    label: "Road map",
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
    maxZoom: 19,
  },
  satellite: {
    id: "satellite",
    label: "Satellite",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution:
      'Tiles &copy; <a href="https://www.esri.com/">Esri</a> — Source: Esri, Vantor, Earthstar Geographics, and the GIS User Community',
    maxZoom: 19,
  },
};

export const TAMIL_NADU_MAP_CENTER: [number, number] = [10.9, 78.4];

export const TAMIL_NADU_COORDINATE_BOUNDS = {
  latitude: [8.0, 13.6] as const,
  longitude: [76.2, 80.4] as const,
};
