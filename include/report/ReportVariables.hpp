#pragma once

#include "report/ReportVisitorBase.hpp"

#include "slang/analysis/AnalysisManager.h"
#include "slang/ast/symbols/VariableSymbols.h"
#include "slang/ast/types/NetType.h"

#include <algorithm>

namespace slang::report {

struct VariableInfo {
  std::string name;
  std::string type;
  uint64_t width;
  std::string kind;
  uint64_t drivers;
  SourceLocation location;
};

/// Visitor for printing variable / net declarations.
class ReportVariables
    : public ReportVisitorBase<ReportVariables, VariableInfo> {
  analysis::AnalysisManager &analysisManager;
  std::vector<uint64_t> widthFilters;
  std::vector<uint64_t> driverCountFilters;

  auto record(ast::ValueSymbol const &symbol, std::string kind) -> void {
    auto path = symbol.getHierarchicalPath();
    if (!acceptSymbol(symbol, path)) {
      return;
    }
    const auto &type = symbol.getType();
    const auto width = reportWidth(type);
    if (!widthMatches(width, widthFilters)) {
      return;
    }
    const auto driverCount =
        analysisManager.getDrivers(canonicalValueSymbol(symbol)).size();
    if (!driverCountFilters.empty() &&
        std::ranges::find(driverCountFilters, driverCount) ==
            driverCountFilters.end()) {
      return;
    }
    items.push_back(VariableInfo{
        .name = std::move(path),
        .type = type.toString(),
        .width = width,
        .kind = std::move(kind),
        .drivers = driverCount,
        .location = symbol.location,
    });
  }

public:
  explicit ReportVariables(ast::Compilation &compilation,
                           analysis::AnalysisManager &analysisManager,
                           std::vector<uint64_t> widths = {},
                           std::vector<uint64_t> driverCounts = {})
      : ReportVisitorBase(compilation), analysisManager(analysisManager),
        widthFilters(std::move(widths)),
        driverCountFilters(std::move(driverCounts)) {}

  auto tableHeader() const -> netlist::Utilities::Row {
    return {"Name", "Type", "Width", "Kind", "Drivers", "Location"};
  }

  void appendItemRows(netlist::Utilities::Table &table,
                      VariableInfo const &var) const {
    table.push_back(netlist::Utilities::Row{
        var.name, var.type, std::to_string(var.width), var.kind,
        std::to_string(var.drivers), locationStr(var.location)});
  }

  void emitJsonItem(JsonWriter &writer, VariableInfo const &var) const {
    writer.startObject();
    writer.writeProperty("name");
    writer.writeValue(var.name);
    writer.writeProperty("type");
    writer.writeValue(var.type);
    writer.writeProperty("width");
    writer.writeValue(var.width);
    writer.writeProperty("kind");
    writer.writeValue(var.kind);
    writer.writeProperty("drivers");
    writer.writeValue(var.drivers);
    writer.writeProperty("location");
    writer.writeValue(locationStr(var.location));
    writer.endObject();
  }

  void handle(const ast::VariableSymbol &symbol) { record(symbol, "var"); }

  void handle(const ast::NetSymbol &symbol) {
    record(symbol, std::string(symbol.netType.name));
  }
};

} // namespace slang::report
