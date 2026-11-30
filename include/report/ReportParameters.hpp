#pragma once

#include "report/ReportVisitorBase.hpp"

#include "slang/ast/symbols/InstanceSymbols.h"
#include "slang/ast/symbols/ParameterSymbols.h"

namespace slang::report {

struct ParameterInfo {
  std::string name;
  std::string_view kind;
  std::string type;
  std::string value;
  SourceLocation location;
};

/// Visitor for the evaluated values of declared parameters and localparams.
class ReportParameters
    : public ReportVisitorBase<ReportParameters, ParameterInfo> {
  static auto tableValue(std::string_view value) -> std::string {
    std::string escaped;
    escaped.reserve(value.size());
    for (char c : value) {
      switch (c) {
      case '\n':
        escaped += "\\n";
        break;
      case '\r':
        escaped += "\\r";
        break;
      case '\t':
        escaped += "\\t";
        break;
      default:
        escaped += c;
        break;
      }
    }
    return escaped;
  }

public:
  explicit ReportParameters(ast::Compilation &compilation)
      : ReportVisitorBase(compilation) {}

  auto tableHeader() const -> netlist::Utilities::Row {
    return {"Name", "Kind", "Type", "Value", "Location"};
  }

  void appendItemRows(netlist::Utilities::Table &table,
                      ParameterInfo const &param) const {
    table.push_back(netlist::Utilities::Row{param.name, std::string(param.kind),
                                            param.type, tableValue(param.value),
                                            locationStr(param.location)});
  }

  void emitJsonItem(JsonWriter &writer, ParameterInfo const &param) const {
    writer.startObject();
    writer.writeProperty("name");
    writer.writeValue(param.name);
    writer.writeProperty("kind");
    writer.writeValue(param.kind);
    writer.writeProperty("type");
    writer.writeValue(param.type);
    writer.writeProperty("value");
    writer.writeValue(param.value);
    writer.writeProperty("location");
    writer.writeValue(locationStr(param.location));
    writer.endObject();
  }

  void handle(ast::InstanceSymbol const &symbol) {
    if (!symbol.body.flags.has(ast::InstanceFlags::Uninstantiated)) {
      visitDefault(symbol);
    }
  }

  void handle(ast::ParameterSymbol const &symbol) {
    if (symbol.isFromGenvar()) {
      return;
    }
    auto path = symbol.getHierarchicalPath();
    if (!acceptSymbol(symbol, path)) {
      return;
    }
    items.push_back(ParameterInfo{
        .name = std::move(path),
        .kind = symbol.isLocalParam() ? "localparam" : "parameter",
        .type = symbol.getType().toString(),
        .value = symbol.getValue().toString(SVInt::MAX_BITS,
                                            /*exactUnknowns=*/true),
        .location = symbol.location,
    });
  }
};

} // namespace slang::report
