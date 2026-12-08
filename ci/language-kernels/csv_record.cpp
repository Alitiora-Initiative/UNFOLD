#include <iostream>
#include <string>
#include <vector>

/* Split one RFC 4180 record from argv[1]. Fields are separated by unit separator. */

int main(int argc, char **argv) {
    if (argc != 2) {
        std::cerr << "usage: csv_record RECORD\n";
        return 2;
    }
    const std::string record = argv[1];
    std::vector<std::string> fields;
    std::string current;
    bool quoted = false;
    for (size_t index = 0; index < record.size(); ++index) {
        const char character = record[index];
        if (quoted) {
            if (character == '"') {
                if (index + 1 < record.size() && record[index + 1] == '"') {
                    current.push_back('"');
                    ++index;
                } else {
                    quoted = false;
                }
            } else {
                current.push_back(character);
            }
            continue;
        }
        if (character == '"') {
            quoted = true;
        } else if (character == ',') {
            fields.push_back(current);
            current.clear();
        } else {
            current.push_back(character);
        }
    }
    if (quoted) {
        std::cerr << "unterminated quote\n";
        return 2;
    }
    fields.push_back(current);
    for (size_t index = 0; index < fields.size(); ++index) {
        if (index > 0) std::cout << '\x1f';
        std::cout << fields[index];
    }
    std::cout << '\n';
    return 0;
}
