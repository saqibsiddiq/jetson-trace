"""Canonical catalog schema and the mapping from datasheet labels to canonical attributes.

This file is the single place where the catalog is defined. Adding support for a new
label is a one-line change to LABEL_RULES; adding a column is a change to ATTRIBUTES.
Nothing in here contains product values: values only ever come from the PDFs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import normalize as N


@dataclass(frozen=True)
class Attribute:
    id: str
    name: str  # human column header
    group: str
    dtype: str  # number | integer | text | flag | list
    unit: str | None
    applies_to: str  # which product categories the field is meaningful for
    meaning: str
    why: str  # why it matters for product selection
    normalization: str = ""


A = Attribute
ATTRIBUTES: list[Attribute] = [
    # --- identity -------------------------------------------------------------------------
    A(
        "product_name",
        "Product name",
        "Identity",
        "text",
        None,
        "All",
        "Product name as printed in the datasheet title.",
        "Primary lookup key for customers and Sales.",
        "Verbatim title text.",
    ),
    A(
        "manufacturer",
        "Manufacturer",
        "Identity",
        "text",
        None,
        "All",
        "Company that makes the product.",
        "Partner systems vs NVIDIA first-party.",
        "The printed Manufacturer row. If none, the maker named in the PDF Title metadata, the file-name prefix and a printed spec row, all three agreeing (method document_metadata). A file name alone is never used.",
    ),
    A(
        "product_category",
        "Product category",
        "Identity",
        "text",
        None,
        "All",
        "Module, Developer Kit, Board Kit, or Integrated System.",
        "A bare module needs a carrier board; a partner platform may still need an enclosure. First qualification question.",
        "'Device Type' row mapped; if absent, a documented structural rule infers 'Integrated System'.",
    ),
    A(
        "product_line",
        "Product line",
        "Identity",
        "text",
        None,
        "Partner systems",
        "Manufacturer's product line / series.",
        "Lets distributors find sibling products.",
        "Verbatim.",
    ),
    A(
        "platform",
        "Compute platform",
        "Identity",
        "text",
        None,
        "All",
        "NVIDIA Jetson or NVIDIA IGX.",
        "IGX targets industrial/medical functional safety; Jetson targets embedded edge AI.",
        "Verbatim.",
    ),
    A(
        "module_family",
        "Module family",
        "Identity",
        "text",
        None,
        "All",
        "Jetson/IGX module family (e.g. Jetson AGX Orin).",
        "Software/pin compatibility and family-level comparisons.",
        "Verbatim.",
    ),
    A(
        "installed_module",
        "Installed / base module",
        "Identity",
        "text",
        None,
        "Systems, kits",
        "Specific compute module inside a system or kit, when the document names it.",
        "Determines the compute a system actually exposes.",
        "Table 'Compute Modules' row, else 'built on the X module' in the summary. Never inferred from family.",
    ),
    A(
        "installed_module_product_id",
        "Installed module catalog ID",
        "Identity",
        "text",
        None,
        "Systems, kits",
        "Catalog product_id of the installed module, only on an exact name match.",
        "Allows module-level evidence to be shown alongside the system without copying it.",
        "Exact, case-insensitive name match against catalog product names. Blank if the module is not in the catalog.",
    ),
    A(
        "part_number",
        "Part number (P/N)",
        "Identity",
        "text",
        None,
        "All",
        "Orderable part number stated in the document.",
        "Ordering accuracy.",
        "Summary regex 'P/N ...'; first P/N only; flagged for review.",
    ),
    A(
        "lifecycle_status",
        "Lifecycle status",
        "Identity",
        "text",
        None,
        "All",
        "Active or EOL as stated.",
        "EOL products should not be recommended for new designs.",
        "Verbatim.",
    ),
    A(
        "sdk_support",
        "JetPack / SDK",
        "Software",
        "text",
        None,
        "All",
        "Software stack version stated.",
        "Software compatibility with the customer's stack.",
        "Verbatim.",
    ),
    # --- compute --------------------------------------------------------------------------
    A(
        "mig_support",
        "MIG capability",
        "Compute",
        "flag",
        None,
        "Modules, kits",
        "GPU partitioning mentioned in the summary.",
        "Workload isolation.",
        "Explicit MIG-capable phrase.",
    ),
    A(
        "codec_summary",
        "Video engines",
        "Compute",
        "text",
        None,
        "Modules, kits",
        "Video engine description from summary.",
        "Video encode and decode planning.",
        "Verbatim phrase.",
    ),
    A(
        "gpu_architecture",
        "GPU architecture",
        "Compute",
        "text",
        None,
        "Modules, kits",
        "NVIDIA GPU generation.",
        "Feature support (e.g. FP4 on Blackwell, sparsity on Ampere).",
        "Verbatim.",
    ),
    A(
        "gpu_cuda_cores",
        "CUDA cores",
        "Compute",
        "integer",
        "cores",
        "Modules, kits",
        "GPU CUDA core count.",
        "Rough GPU size within one architecture.",
        "Thousands separators removed.",
    ),
    A(
        "tensor_cores",
        "Tensor cores",
        "Compute",
        "integer",
        "cores",
        "Modules, kits",
        "Tensor core count. 0 only when the document prints 0.",
        "DL acceleration.",
        "Explicit 0 kept; absence left blank.",
    ),
    A(
        "nvdla_engines",
        "NVDLA engines",
        "Compute",
        "integer",
        "engines",
        "Modules, kits",
        "Deep-learning accelerator engines.",
        "Offload for always-on inference.",
        "Explicit 0 kept; absence left blank.",
    ),
    A(
        "cpu_cores",
        "CPU cores",
        "Compute",
        "integer",
        "cores",
        "Modules, kits",
        "CPU core count.",
        "Pre/post-processing headroom.",
        "Verbatim count.",
    ),
    A(
        "ai_tops",
        "AI performance (TOPS)",
        "Compute",
        "number",
        "TOPS",
        "All",
        "Maximum AI performance in TOPS as printed. Precision/sparsity are in 'AI performance basis'.",
        "Headline sizing metric — only comparable when the basis matches.",
        "Per mode (see Configurations). Basis from table row or a matching summary figure; otherwise 'not stated'.",
    ),
    A(
        "ai_tops_basis",
        "AI performance basis",
        "Compute",
        "text",
        None,
        "All",
        "Precision and sparsity the TOPS figure was measured at.",
        "Prevents comparing sparse INT8 with dense INT8 or FP4.",
        "'AI Performance Basis' row, else matching 'N INT8 TOPS (sparse)' in summary, else 'Not stated'.",
    ),
    A(
        "fp4_tflops",
        "FP4 AI performance (TFLOPS)",
        "Compute",
        "number",
        "TFLOPS",
        "Blackwell modules/kits",
        "Peak FP4 AI performance.",
        "Blackwell-generation sizing; not comparable to INT8 TOPS.",
        "Thousands separators removed.",
    ),
    A(
        "fp32_tflops",
        "FP32 performance (TFLOPS)",
        "Compute",
        "number",
        "TFLOPS",
        "All",
        "Peak FP32 throughput.",
        "The only metric present on every generation — the fairest cross-generation number.",
        "Per mode.",
    ),
    A(
        "fp16_perf_summary",
        "FP16 from summary (TFLOPS)",
        "Compute",
        "number",
        "TFLOPS",
        "Older modules",
        "FP16 figure stated only in the summary paragraph.",
        "Only compute figure for Nano/TX2 besides FP32.",
        "Summary regex; GFLOPS converted to TFLOPS (÷1000).",
    ),
    # --- memory / storage -----------------------------------------------------------------
    A(
        "memory_gb",
        "Memory (GB)",
        "Memory & storage",
        "number",
        "GB",
        "All",
        "RAM capacity as stated for the product.",
        "Model size, batch size, multi-stream capacity.",
        "GB.",
    ),
    A(
        "memory_type",
        "Memory type",
        "Memory & storage",
        "text",
        None,
        "Modules, kits",
        "DRAM technology.",
        "Bandwidth class.",
        "Verbatim.",
    ),
    A(
        "memory_bandwidth_gbps",
        "Memory bandwidth (GB/s)",
        "Memory & storage",
        "number",
        "GB/s",
        "Modules, kits",
        "Peak DRAM bandwidth.",
        "Often the real limit for LLM/transformer inference.",
        "Per mode.",
    ),
    A(
        "onboard_storage_gb",
        "Onboard storage (GB)",
        "Memory & storage",
        "number",
        "GB",
        "Systems",
        "Storage shipped in the system (eMMC/NVMe). Not RAM.",
        "Whether extra storage must be purchased.",
        "GB.",
    ),
    A(
        "drive_bays_2_5in",
        '2.5" drive bays',
        "Memory & storage",
        "integer",
        "bays",
        "Systems",
        "2.5-inch drive bays.",
        "Local recording/logging capacity.",
        "Whole count. Remove thousands separators.",
    ),
    # --- power / thermal ------------------------------------------------------------------
    A(
        "module_power_min_w",
        "Module power envelope min (W)",
        "Power & thermal",
        "number",
        "W",
        "Modules, kits",
        "Lower end of the module's configurable power envelope.",
        "Lowest-power operating point.",
        "From 'a–b W'. Per mode.",
    ),
    A(
        "module_power_max_w",
        "Module power envelope max (W)",
        "Power & thermal",
        "number",
        "W",
        "Modules, kits",
        "Upper end of the module power envelope. Module only — not total system power.",
        "Thermal design and power budget for the compute module.",
        "From 'a–b W'. Per mode.",
    ),
    A(
        "power_without_dgpu_w",
        "Power ceiling without dGPU (W)",
        "Power & thermal",
        "number",
        "W",
        "Board kits",
        "Power limit in the no-dGPU configuration.",
        "Prevents pairing a conditional limit with a different GPU configuration.",
        "Explicit summary phrase only.",
    ),
    A(
        "system_max_power_w",
        "System max power consumption (W)",
        "Power & thermal",
        "number",
        "W",
        "Systems",
        "Whole-system maximum power consumption as stated.",
        "Power-supply and vehicle/battery budget.",
        "Verbatim W.",
    ),
    A(
        "input_voltage_min_v",
        "DC input min (V)",
        "Power & thermal",
        "number",
        "V",
        "Systems",
        "Minimum supported DC input voltage.",
        "Direct connection to 12/24/48 V vehicle or industrial rails.",
        "From 'a–b V'.",
    ),
    A(
        "input_voltage_max_v",
        "DC input max (V)",
        "Power & thermal",
        "number",
        "V",
        "Systems",
        "Maximum supported DC input voltage.",
        "As above.",
        "From 'a–b V'.",
    ),
    A(
        "module_ttp_max_c",
        "Module max TTP temp (°C)",
        "Power & thermal",
        "number",
        "°C",
        "Modules",
        "Maximum thermal-transfer-plate temperature. NOT an ambient rating.",
        "Thermal solution design.",
        "°C.",
    ),
    A(
        "module_tj_max_c",
        "Module max junction temp (°C)",
        "Power & thermal",
        "number",
        "°C",
        "Modules",
        "Maximum silicon junction temperature. NOT an ambient rating.",
        "Thermal solution design.",
        "°C.",
    ),
    A(
        "operating_temp_min_c",
        "Operating temp min (°C)",
        "Power & thermal",
        "number",
        "°C",
        "Systems, kits",
        "Minimum ambient operating temperature of the device.",
        "Outdoor/cold deployments.",
        "°C.",
    ),
    A(
        "operating_temp_max_c",
        "Operating temp max (°C)",
        "Power & thermal",
        "number",
        "°C",
        "Systems, kits",
        "Maximum ambient operating temperature of the device.",
        "Hot enclosures, factory floors.",
        "°C. Read together with 'Operating temp condition'.",
    ),
    A(
        "operating_temp_condition",
        "Operating temp condition",
        "Power & thermal",
        "text",
        None,
        "Systems, kits",
        "Conditions attached to the operating range (airflow, power mode, peripherals).",
        "A range with conditions is not an unconditional rating.",
        "Verbatim, comma list.",
    ),
    A(
        "cooling",
        "Cooling",
        "Power & thermal",
        "text",
        None,
        "Systems",
        "Fanless / fan.",
        "Dust, maintenance, sealed enclosures.",
        "Verbatim.",
    ),
    # --- I/O ------------------------------------------------------------------------------
    A(
        "ethernet_ports",
        "Ethernet ports",
        "I/O",
        "integer",
        "ports",
        "Systems, kits",
        "Number of Ethernet ports.",
        "Camera/sensor networks.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "max_ethernet_speed_gbps",
        "Ethernet speed (Gbps)",
        "I/O",
        "number",
        "Gbps",
        "All",
        "Maximum Ethernet speed in the table or advertised lane speed in the summary. Check the qualifiers.",
        "Backhaul and high-bandwidth sensors.",
        "'1GbE' -> 1.",
    ),
    A(
        "sfp_qsfp_ports",
        "SFP/QSFP ports",
        "I/O",
        "integer",
        "ports",
        "Systems, kits",
        "Optical/DAC cage count. A QSFP cage may carry several lanes.",
        "High-speed networking.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "poe",
        "PoE",
        "I/O",
        "flag",
        None,
        "Systems",
        "Power-over-Ethernet supply listed.",
        "Powering IP cameras without extra cabling.",
        "Yes/No. 'opt' in summary raises an optional-feature review flag.",
    ),
    A(
        "poe_option",
        "PoE option",
        "I/O",
        "text",
        None,
        "Systems",
        "Optional PoE configuration mentioned in prose.",
        "Check order code before specifying powered devices.",
        "Set only for an explicit optional marker.",
    ),
    A(
        "poe_ports",
        "PoE ports",
        "I/O",
        "integer",
        "ports",
        "Systems",
        "Number of PoE ports.",
        "Camera count without injectors.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "poe_standard",
        "PoE standard",
        "I/O",
        "text",
        None,
        "Systems",
        "IEEE standard (802.3af = 15.4 W/port class, 802.3at = 30 W/port class).",
        "Which cameras can be powered.",
        "Verbatim.",
    ),
    A(
        "poe_budget_w",
        "PoE total budget (W)",
        "I/O",
        "number",
        "W",
        "Systems",
        "Total PoE power budget across ports.",
        "Aggregate camera power.",
        "Convert to the column unit.",
    ),
    A(
        "usb_ports",
        "USB ports",
        "I/O",
        "integer",
        "ports",
        "Systems",
        "Total USB ports listed.",
        "Peripherals, USB cameras.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "hdmi",
        "HDMI",
        "I/O",
        "flag",
        None,
        "Systems",
        "HDMI output listed.",
        "Local display.",
        "Explicit Yes or No.",
    ),
    A(
        "displayport",
        "DisplayPort",
        "I/O",
        "flag",
        None,
        "Systems",
        "DisplayPort output listed.",
        "Local display.",
        "Explicit Yes or No.",
    ),
    A(
        "mipi_camera_inputs",
        "MIPI CSI camera inputs",
        "I/O",
        "integer",
        "inputs",
        "Systems",
        "MIPI CSI camera connectors.",
        "Short-reach embedded cameras.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "gmsl_camera_inputs",
        "GMSL camera inputs",
        "I/O",
        "integer",
        "inputs",
        "Systems",
        "GMSL (serialised, long-reach) camera inputs.",
        "Vehicle/railway multi-camera rigs.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "can_bus",
        "CAN bus",
        "I/O",
        "flag",
        None,
        "Systems",
        "CAN interface listed.",
        "Vehicle and machine control.",
        "Explicit Yes or No.",
    ),
    A(
        "can_ports",
        "CAN ports",
        "I/O",
        "integer",
        "ports",
        "Systems",
        "Number of CAN ports.",
        "Separate vehicle networks.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "serial_com",
        "Serial COM",
        "I/O",
        "flag",
        None,
        "Systems",
        "RS-232/422/485 listed.",
        "Legacy industrial devices.",
        "Explicit Yes or No.",
    ),
    A(
        "serial_ports",
        "Serial ports",
        "I/O",
        "integer",
        "ports",
        "Systems",
        "Number of serial ports.",
        "Legacy device capacity.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "digital_io",
        "Digital I/O",
        "I/O",
        "flag",
        None,
        "Systems",
        "Digital I/O listed.",
        "Triggers, PLC signals.",
        "Explicit Yes or No.",
    ),
    A(
        "dio_channels_total",
        "Digital I/O channels (total)",
        "I/O",
        "integer",
        "channels",
        "Systems",
        "Total DIO channels.",
        "Combined signal capacity.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "di_channels",
        "Digital input channels",
        "I/O",
        "integer",
        "channels",
        "Systems",
        "Number of discrete input signals.",
        "Sensor inputs.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "do_channels",
        "Digital output channels",
        "I/O",
        "integer",
        "channels",
        "Systems",
        "Number of discrete output signals.",
        "Control outputs.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "m2_slot",
        "M.2 slot",
        "I/O",
        "flag",
        None,
        "Systems",
        "M.2 expansion listed.",
        "Storage, Wi-Fi, 5G modules.",
        "Explicit Yes or No.",
    ),
    A(
        "m2_slots",
        "M.2 slot count",
        "I/O",
        "integer",
        "slots",
        "Systems",
        "Number of M.2 slots.",
        "Storage and wireless expansion.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "m2_keys",
        "M.2 keys / sizes",
        "I/O",
        "list",
        None,
        "Systems",
        "M.2 key types and lengths.",
        "Which cards physically fit.",
        "Comma list -> '; '.",
    ),
    A(
        "mpcie",
        "Mini-PCIe",
        "I/O",
        "flag",
        None,
        "Systems",
        "Mini PCIe interface listed.",
        "Expansion compatibility.",
        "Explicit Yes or No.",
    ),
    A(
        "mpcie_slots",
        "Mini-PCIe slot count",
        "I/O",
        "integer",
        "slots",
        "Systems",
        "Number of Mini PCIe slots.",
        "Expansion capacity.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "pcie_max_gen",
        "PCIe max generation",
        "I/O",
        "integer",
        "gen",
        "All",
        "Highest PCIe generation stated.",
        "Expansion card bandwidth.",
        "Whole count. Remove thousands separators.",
    ),
    A(
        "sim_slot",
        "SIM slot",
        "I/O",
        "flag",
        None,
        "Systems",
        "SIM slot listed.",
        "Cellular readiness.",
        "Explicit Yes or No.",
    ),
    A(
        "sd_card",
        "SD/TF card",
        "I/O",
        "flag",
        None,
        "Systems",
        "Removable SD or TF storage listed.",
        "Removable storage requirements.",
        "Explicit Yes or No.",
    ),
    A(
        "wifi_bt",
        "Wi-Fi/Bluetooth",
        "Connectivity",
        "flag",
        None,
        "Systems",
        "Wi-Fi/Bluetooth listed (may be via module).",
        "Wireless connectivity.",
        "Explicit Yes or No.",
    ),
    A(
        "cellular",
        "Cellular",
        "Connectivity",
        "text",
        None,
        "Systems",
        "Cellular generation listed (may be via M.2/mPCIe module).",
        "Remote deployments.",
        "Verbatim.",
    ),
    # --- physical -------------------------------------------------------------------------
    A(
        "form_factor",
        "Form factor / connector",
        "Physical",
        "text",
        None,
        "Modules (kits inherit module text)",
        "Module connector and board size.",
        "Carrier-board compatibility.",
        "Verbatim. On kits this describes the module, not the kit.",
    ),
    A(
        "dim_1_mm",
        "Dimension 1 (mm)",
        "Physical",
        "number",
        "mm",
        "Systems, kits",
        "First dimension as printed.",
        "Enclosure fit.",
        "Order as printed; axis order is not standardised across vendors.",
    ),
    A(
        "dim_2_mm",
        "Dimension 2 (mm)",
        "Physical",
        "number",
        "mm",
        "Systems, kits",
        "Second dimension as printed.",
        "Enclosure fit.",
        "Convert to the column unit.",
    ),
    A(
        "dim_3_mm",
        "Dimension 3 (mm)",
        "Physical",
        "number",
        "mm",
        "Systems, kits",
        "Third dimension as printed.",
        "Enclosure fit.",
        "Convert to the column unit.",
    ),
    A(
        "weight_g",
        "Weight (g)",
        "Physical",
        "number",
        "g",
        "Systems",
        "Product mass.",
        "Drones, robots, vehicle mounts.",
        "Convert to the column unit.",
    ),
    A(
        "ip_rating",
        "IP rating",
        "Physical",
        "text",
        None,
        "Systems",
        "Ingress protection rating.",
        "Dust/water exposure.",
        "Verbatim.",
    ),
    A(
        "mounting",
        "Mounting",
        "Physical",
        "list",
        None,
        "Systems",
        "Supported mounting methods.",
        "Cabinet/DIN/vehicle installation.",
        "Trim items and separate with semicolons.",
    ),
    A(
        "shock_rating",
        "Shock rating",
        "Physical",
        "text",
        None,
        "Systems",
        "Published shock test or rating.",
        "Vehicle/rail/industrial qualification.",
        "Verbatim.",
    ),
    A(
        "vibration_rating",
        "Vibration rating",
        "Physical",
        "text",
        None,
        "Systems",
        "Published vibration test or rating.",
        "Vibration qualification.",
        "Verbatim.",
    ),
    A(
        "humidity_rating",
        "Humidity rating",
        "Physical",
        "text",
        None,
        "Systems",
        "Published humidity range and conditions.",
        "Environmental suitability.",
        "Verbatim.",
    ),
    A(
        "certifications",
        "Certifications",
        "Compliance",
        "list",
        None,
        "Systems",
        "Compliance marks and test standards listed.",
        "Market access; EN50155 for railway.",
        "Comma list -> '; '.",
    ),
    A(
        "application_domains",
        "Application domains",
        "Compliance",
        "list",
        None,
        "Systems",
        "Named application areas.",
        "Identify vendor-targeted use cases.",
        "Trim items and separate with semicolons.",
    ),
    # --- ecosystem ------------------------------------------------------------------------
    A(
        "marketplace_listings",
        "Marketplace listings",
        "Ecosystem",
        "list",
        None,
        "Systems",
        "Named marketplaces.",
        "Find the product listing.",
        "Trim items and separate with semicolons.",
    ),
    A(
        "partner_programs",
        "Partner programs",
        "Ecosystem",
        "list",
        None,
        "Systems",
        "Partner affiliations.",
        "Channel identification.",
        "Trim items and separate with semicolons.",
    ),
    A(
        "product_summary",
        "Datasheet summary text",
        "Source",
        "text",
        None,
        "All",
        "The free-text summary paragraph under the title.",
        "Context only. Structured filters use separate evidence rows.",
        "Verbatim, whitespace collapsed.",
    ),
]
ATTR = {a.id: a for a in ATTRIBUTES}


# ------------------------------------------------------------------------------------------
# Label rules: datasheet label (after removing any ", <X> mode" suffix) -> list of
# (attribute_id, parsed) pairs. Each handler gets the raw cell text.
# ------------------------------------------------------------------------------------------
Handler = Callable[[str], list[tuple[str, N.Parsed]]]


def one(attr: str, parser) -> Handler:
    return lambda raw: [(attr, parser(raw))]


def qty(attr: str, unit: str, unit_optional: bool = False) -> Handler:
    return lambda raw: [(attr, N.parse_quantity(raw, unit, unit_optional=unit_optional))]


def rng(lo: str, hi: str, unit: str) -> Handler:
    def h(raw):
        a, b = N.parse_range(raw, unit)
        return [(lo, a), (hi, b)]

    return h


def dims(raw):
    a, b, c = N.parse_dimensions(raw)
    return [("dim_1_mm", a), ("dim_2_mm", b), ("dim_3_mm", c)]


LABEL_RULES: dict[str, Handler] = {
    # identity / ecosystem
    "Manufacturer": one("manufacturer", N.parse_text),
    "Product Line": one("product_line", N.parse_text),
    "Device Type": one("product_category", N.parse_text),  # mapped to category in pipeline
    "Compute Platforms": one("platform", N.parse_text),
    "Compute Module Families": one("module_family", N.parse_text),
    "Compute Modules": one("installed_module", N.parse_text),
    "Lifecycle Status": one("lifecycle_status", N.parse_text),
    "SDK Support": one("sdk_support", N.parse_text),
    "Marketplace Listings": one("marketplace_listings", N.parse_list),
    "Partner Programs": one("partner_programs", N.parse_list),
    # compute
    "GPU Architecture": one("gpu_architecture", N.parse_text),
    "GPU CUDA Cores": one("gpu_cuda_cores", N.parse_integer),
    "Tensor Cores": one("tensor_cores", N.parse_integer),
    "NVDLA Engines": one("nvdla_engines", N.parse_integer),
    "CPU Cores": one("cpu_cores", N.parse_integer),
    "Max AI Performance (TOPS)": qty("ai_tops", "TOPS"),
    "AI Performance Basis": one("ai_tops_basis", N.parse_basis),
    "Max FP4 AI Performance (TFLOPS)": qty("fp4_tflops", "TFLOPS"),
    "Max FP32 TFLOPS": qty("fp32_tflops", "TFLOPS"),
    # memory / storage
    "Memory": qty("memory_gb", "GB"),
    "Memory Type": one("memory_type", N.parse_text),
    "Memory Bandwidth (GB/s)": qty("memory_bandwidth_gbps", "GB/s", unit_optional=True),
    "Onboard Storage": qty("onboard_storage_gb", "GB"),
    '2.5" Drive Bays': one("drive_bays_2_5in", N.parse_integer),
    # power / thermal
    "Power Envelope": rng("module_power_min_w", "module_power_max_w", "W"),
    "Max Power Consumption": qty("system_max_power_w", "W"),
    "Power Input": rng("input_voltage_min_v", "input_voltage_max_v", "V"),
    "Module Max TTP Temperature": qty("module_ttp_max_c", "°C"),
    "Module Max Junction Temperature": qty("module_tj_max_c", "°C"),
    "Max Operating Temp (device)": qty("operating_temp_max_c", "°C"),
    "Min Operating Temp (device)": qty("operating_temp_min_c", "°C"),
    "Operating Temp Condition": one("operating_temp_condition", N.parse_list),
    "Cooling": one("cooling", N.parse_text),
    # I/O
    "Ethernet Ports": one("ethernet_ports", N.parse_integer),
    "Max Ethernet Speed": one("max_ethernet_speed_gbps", N.parse_ethernet_speed),
    "SFP/QSFP Ports": one("sfp_qsfp_ports", N.parse_integer),
    "PoE": one("poe", N.parse_flag),
    "PoE Port Count": one("poe_ports", N.parse_integer),
    "PoE Standard": one("poe_standard", N.parse_text),
    "PoE Total Power Budget (W)": qty("poe_budget_w", "W"),
    "USB Ports": one("usb_ports", N.parse_integer),
    "HDMI": one("hdmi", N.parse_flag),
    "DisplayPort": one("displayport", N.parse_flag),
    "MIPI Camera Inputs": one("mipi_camera_inputs", N.parse_integer),
    "GMSL Camera Inputs": one("gmsl_camera_inputs", N.parse_integer),
    "CAN Bus": one("can_bus", N.parse_flag),
    "CAN Port Count": one("can_ports", N.parse_integer),
    "Serial COM": one("serial_com", N.parse_flag),
    "Serial Port Count": one("serial_ports", N.parse_integer),
    "Digital IO": one("digital_io", N.parse_flag),
    "Digital I/O Channels (Total)": one("dio_channels_total", N.parse_integer),
    "Digital Input Channels": one("di_channels", N.parse_integer),
    "Digital Output Channels": one("do_channels", N.parse_integer),
    "M.2 Slot": one("m2_slot", N.parse_flag),
    "M.2 Slot Count": one("m2_slots", N.parse_integer),
    "M.2 Slots (Key / Size)": one("m2_keys", N.parse_list),
    "mPCIe": one("mpcie", N.parse_flag),
    "Mini-PCIe Slot Count": one("mpcie_slots", N.parse_integer),
    "PCIe Max Generation": one("pcie_max_gen", N.parse_pcie_gen),
    "SIM Slot": one("sim_slot", N.parse_flag),
    "SD/TF Card": one("sd_card", N.parse_flag),
    "WiFi/Bluetooth": one("wifi_bt", N.parse_flag),
    "Cellular": one("cellular", N.parse_text),
    # physical / compliance
    "Form Factor": one("form_factor", N.parse_text),
    "Dimensions": dims,
    "Weight": qty("weight_g", "g"),
    "IP Rating": one("ip_rating", N.parse_text),
    "Mounting Type": one("mounting", N.parse_list),
    "Shock Rating": one("shock_rating", N.parse_text),
    "Vibration Rating": one("vibration_rating", N.parse_text),
    "Humidity Rating": one("humidity_rating", N.parse_text),
    "Certifications": one("certifications", N.parse_list),
    "Application Domains": one("application_domains", N.parse_list),
}

DEVICE_TYPE_TO_CATEGORY = {
    "system-on-module": "Module",
    "developer kit": "Developer Kit",
    "board kit": "Board Kit",
}

# Keyword rules for device-type wording used by other vendors (checked in order, whole words).
CATEGORY_KEYWORDS = [
    (r"developer kit|dev kit|devkit|evaluation kit|eval kit|starter kit", "Developer Kit"),
    (r"board kit|carrier board kit", "Board Kit"),
    (r"system[- ]on[- ]module|\bsom\b|compute module|\bmodule\b", "Module"),
    (r"box pc|embedded (?:pc|computer|system)|edge (?:ai )?(?:computer|system|box|server|pc)|industrial (?:pc|computer)|"
     r"fanless (?:pc|computer|system)|gateway|nvr|integrated system|\bsystem\b|\bcomputer\b", "Integrated System"),
]


def category_for(device_type: str) -> str | None:
    import re as _r
    t = device_type.strip().lower()
    if t in DEVICE_TYPE_TO_CATEGORY:
        return DEVICE_TYPE_TO_CATEGORY[t]
    for pat, cat in CATEGORY_KEYWORDS:
        if _r.search(pat, t):
            return cat
    return None

# Attributes that are shown per operating mode in the Configurations sheet.
MODE_ATTRIBUTES = [
    "ai_tops",
    "ai_tops_basis",
    "fp4_tflops",
    "fp32_tflops",
    "module_power_min_w",
    "module_power_max_w",
    "memory_bandwidth_gbps",
]

# Catalog columns that also get a "(Super mode)" column, because the datasheets carry them.
SUPER_MODE_COLUMNS = [
    "ai_tops",
    "fp32_tflops",
    "module_power_min_w",
    "module_power_max_w",
    "memory_bandwidth_gbps",
]


# ------------------------------------------------------------------------------------------
# Forgiving label lookup + no-code aliases (config/label_aliases.json)
# ------------------------------------------------------------------------------------------
import json as _json
import re as _re
from pathlib import Path as _Path

ALIAS_FILE = _Path(__file__).resolve().parents[1] / "config" / "label_aliases.json"


def norm_label(label: str) -> str:
    return _re.sub(r"\s+", " ", (label or "").replace("\u00a0", " ")).strip(" :\t").lower()


_NORMAL_RULES = {norm_label(k): v for k, v in LABEL_RULES.items()}


def _generic_handler(attr: str) -> Handler | None:
    a = ATTR.get(attr)
    if a is None:
        return None
    if a.dtype == "number" and a.unit:
        return qty(attr, a.unit, unit_optional=True)
    if a.dtype == "integer":
        return one(attr, N.parse_integer)
    if a.dtype == "flag":
        return one(attr, N.parse_flag)
    if a.dtype == "list":
        return one(attr, N.parse_list)
    return one(attr, N.parse_text)


def _target_handler(target: str) -> Handler | None:
    if target.startswith("range:"):
        lo, hi = [t.strip() for t in target[6:].split(",", 1)]
        unit = (ATTR.get(lo) and ATTR[lo].unit) or ""
        return rng(lo, hi, unit) if lo in ATTR and hi in ATTR else None
    return _NORMAL_RULES.get(norm_label(target)) or _generic_handler(target)


def load_aliases(path: _Path = ALIAS_FILE) -> dict[str, Handler]:
    """Aliases are configuration, not code. Invalid targets are ignored and reported by validate_aliases()."""
    if not path.exists():
        return {}
    raw = _json.loads(path.read_text()).get("aliases", {})
    out = {}
    for label, target in raw.items():
        h = _target_handler(str(target))
        if h is not None:
            out[norm_label(label)] = h
    return out


def validate_aliases(path: _Path = ALIAS_FILE) -> list[str]:
    if not path.exists():
        return []
    raw = _json.loads(path.read_text()).get("aliases", {})
    return [f"{label!r} -> {target!r}: unknown target" for label, target in raw.items()
            if _target_handler(str(target)) is None]


def resolve_label(label: str) -> tuple[Handler | None, str]:
    """Exact rule, then case/space-insensitive rule, then a configured alias."""
    if label in LABEL_RULES:
        return LABEL_RULES[label], "rule"
    key = norm_label(label)
    if key in _NORMAL_RULES:
        return _NORMAL_RULES[key], "rule"
    aliases = load_aliases()
    if key in aliases:
        return aliases[key], "alias"
    return None, ""
