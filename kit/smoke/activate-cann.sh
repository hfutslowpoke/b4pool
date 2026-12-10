#!/bin/bash
activate_cann() {
    local root
    for root in "${ASCEND_HOME_PATH:-}" /usr/local/Ascend/cann-9.2.1 /opt/conda/Ascend/cann-9.0.0; do
        if [[ -n "$root" && -r "$root/set_env.sh" ]]; then
            printf 'CANN environment %s\n' "$root"
            source "$root/set_env.sh"
            return
        fi
    done
    printf '%s\n' 'CANN set_env.sh could not be found' >&2
    return 1
}
activate_cann
unset -f activate_cann
