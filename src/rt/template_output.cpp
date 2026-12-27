#include "rt/template_output.h"
#include "ParserHelpers.h"

// rt-lint: cold-file template output operation, outside ordinary dispatch
namespace nift::rt {

std::string template_indent_of(const std::string& output, std::size_t scope_start) {
    if (scope_start > output.size()) scope_start = output.size();
    const auto newline = output.find_last_of('\n');
    const std::size_t line_start = newline == std::string::npos || newline < scope_start
        ? scope_start : newline + 1;
    std::string indent = output.substr(line_start);
    for (char c : indent) {
        if (c == ' ' || c == '\t') continue;
        indent.assign(indent.size(), ' ');
        break;
    }
    return indent;
}

void template_append_block(std::string& output, const std::string& text, const std::string& indent) {
    nift::detail::append_indented(output, text, indent, 0);
}

void template_insert(std::string& output, const std::string& text, std::size_t scope_start) {
    template_append_block(output, text, template_indent_of(output, scope_start));
}

} // namespace nift::rt
