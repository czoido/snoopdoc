#include <cmark-gfm.h>
#include <cmark-gfm-core-extensions.h>

#include <nanobind/nanobind.h>
#include <nanobind/stl/string.h>

#include <memory>
#include <string>

namespace nb = nanobind;

namespace {

// The GitHub Flavored Markdown extensions that github.com enables
constexpr const char *EXTENSIONS[] = {"table", "strikethrough", "autolink", "tagfilter", "tasklist"};

// Raw HTML is kept because the input is a local file the user chose to open,
// tagfilter still neutralizes <script>, <iframe> and the like as GitHub does
constexpr int OPTIONS = CMARK_OPT_UNSAFE | CMARK_OPT_FOOTNOTES;

std::string to_html(const std::string &markdown) {
    std::unique_ptr<cmark_parser, decltype(&cmark_parser_free)> parser(cmark_parser_new(OPTIONS), cmark_parser_free);
    for (const char *name : EXTENSIONS) {
        cmark_parser_attach_syntax_extension(parser.get(), cmark_find_syntax_extension(name));
    }
    cmark_parser_feed(parser.get(), markdown.data(), markdown.size());
    std::unique_ptr<cmark_node, decltype(&cmark_node_free)> document(cmark_parser_finish(parser.get()), cmark_node_free);

    char *html = cmark_render_html(document.get(), OPTIONS, cmark_parser_get_syntax_extensions(parser.get()));
    std::string result(html);
    cmark_get_default_mem_allocator()->free(html);
    return result;
}

}  // namespace

NB_MODULE(_core, m) {
    cmark_gfm_core_extensions_ensure_registered();
    m.def("to_html", &to_html, nb::arg("markdown"), "Render GitHub Flavored Markdown to an HTML fragment.");
}
