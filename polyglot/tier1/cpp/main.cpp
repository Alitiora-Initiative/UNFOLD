#include "gguf.hpp"

#include <exception>
#include <iostream>

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: unfold-gguf-inspect MODEL.gguf\n";
        return 64;
    }
    try {
        unfold::gguf::MappedFile file(argv[1]);
        const auto model = unfold::gguf::parse(file.bytes());
        std::cout << "format=GGUF v3\n"
                  << "mapped_bytes=" << file.size() << "\n"
                  << "tensors=" << model.tensor_count << "\n"
                  << "metadata_entries=" << model.metadata_count << "\n"
                  << "alignment=" << model.alignment << "\n"
                  << "data_start=" << model.data_start << "\n";
        for (const auto& tensor : model.tensors) {
            std::cout << "tensor=" << tensor.name << " type=" << tensor.ggml_type
                      << " offset=" << tensor.offset << " bytes=" << tensor.byte_size
                      << " dims=";
            for (std::size_t i = 0; i < tensor.dimensions.size(); ++i) {
                if (i != 0U) std::cout << 'x';
                std::cout << tensor.dimensions[i];
            }
            std::cout << '\n';
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "GGUF rejected: " << error.what() << '\n';
        return 2;
    }
}
