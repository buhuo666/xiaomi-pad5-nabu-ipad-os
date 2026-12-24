/* libGLVM emits stack slots even for half4 values with one use. Scalarize
 * those before AIR -> NIR can turn them into per-fragment scratch traffic.
 * This is only called while holding the GLES bridge lock. Raw Metal AIR is
 * never processed here. The original module belongs to the caller. */
static void *
hm_gles_promote(void *llvm, void *module)
{
    typedef void *(*Create)(void);
    typedef void *(*Clone)(void *);
    typedef void (*Pass)(void *);
    typedef int (*Run)(void *, void *);
    typedef int (*Verify)(void *, int, char **);
    enum { ReturnStatus = 2 }; /* LLVMReturnStatusAction, never abort */
    Create create = (Create)dlsym(llvm, "LLVMCreatePassManager");
    Clone clone = (Clone)dlsym(llvm, "LLVMCloneModule");
    Pass scalarize = (Pass)dlsym(llvm, "LLVMAddScalarReplAggregatesPassSSA");
    Pass promote = (Pass)dlsym(llvm, "LLVMAddPromoteMemoryToRegisterPass");
    Pass dispose = (Pass)dlsym(llvm, "LLVMDisposePassManager");
    Pass disposeModule = (Pass)dlsym(llvm, "LLVMDisposeModule");
    Run run = (Run)dlsym(llvm, "LLVMRunPassManager");
    Verify verify = (Verify)dlsym(llvm, "LLVMVerifyModule");
    if (!create || !clone || !scalarize || !promote || !dispose ||
        !disposeModule || !run || !verify || verify(module, ReturnStatus, NULL))
        return NULL;

    void *copy = clone(module);
    if (!copy) return NULL;
    void *manager = create();
    if (!manager) {
        disposeModule(copy);
        return NULL;
    }
    scalarize(manager);
    promote(manager);
    int changed = run(manager, copy);
    dispose(manager);
    if (!changed || verify(copy, ReturnStatus, NULL)) {
        disposeModule(copy);
        return NULL;
    }
    return copy;
}

static NSData *
hm_glesir_to_air(id function, NSData *own)
{
	if (function == nil || own == nil || [own length] < 4) {
		return own;
	}
	const uint8_t *b = (const uint8_t *)[own bytes];
	if (b[0] == 'B' && b[1] == 'C' && b[2] == 0xc0 && b[3] == 0xde) {
		return own;
	}
	if (![function respondsToSelector:sel_getUid("bitcodeType")]) {
		return own;
	}
	const unsigned bt = ((unsigned (*)(id, SEL))objc_msgSend)(function, sel_getUid("bitcodeType"));
	if (bt != 3 && bt != 1) {
		return own;
	}
	static char kGlesirAirKey;
	NSData *cached = objc_getAssociatedObject(function, &kGlesirAirKey);
	if (cached != nil) {
		return cached;
	}

	typedef void *(*llvm_ctx_create_fn)(void);
	typedef void  (*llvm_ctx_dispose_fn)(void *);
	typedef void  (*llvm_mod_dispose_fn)(void *);
	typedef void *(*llvm_write_bc_fn)(void *);
	typedef const char *(*llvm_buf_start_fn)(void *);
	typedef size_t (*llvm_buf_size_fn)(void *);
	typedef void  (*llvm_buf_dispose_fn)(void *);
	typedef void  (*ogl_init_fn)(void);
	typedef void *(*ogl_gen_ir_fn)(void *, const void *, size_t);

	static void *glesLLVM;
	static pthread_mutex_t glesir_mu = PTHREAD_MUTEX_INITIALIZER;
	static int loaded = 0;
	static llvm_ctx_create_fn fn_ctx_create;
	static llvm_ctx_dispose_fn fn_ctx_dispose;
	static llvm_mod_dispose_fn fn_mod_dispose;
	static llvm_write_bc_fn fn_write_bc;
	static llvm_buf_start_fn fn_buf_start;
	static llvm_buf_size_fn fn_buf_size;
	static llvm_buf_dispose_fn fn_buf_dispose;
	static ogl_gen_ir_fn fn_gen_ir;

	pthread_mutex_lock(&glesir_mu);
	if (!loaded) {
		void *llvm = glesLLVM = dlopen("/usr/lib/libLLVM.dylib", RTLD_NOW);
		void *glvm = dlopen("/System/Library/Frameworks/OpenGLES.framework/libGLVMPlugin.dylib", RTLD_NOW);
		if (llvm && glvm) {
			fn_ctx_create = (llvm_ctx_create_fn)dlsym(llvm, "LLVMContextCreate");
			fn_ctx_dispose = (llvm_ctx_dispose_fn)dlsym(llvm, "LLVMContextDispose");
			fn_mod_dispose = (llvm_mod_dispose_fn)dlsym(llvm, "LLVMDisposeModule");
			fn_write_bc = (llvm_write_bc_fn)dlsym(llvm, "LLVMWriteBitcodeToMemoryBuffer");
			fn_buf_start = (llvm_buf_start_fn)dlsym(llvm, "LLVMGetBufferStart");
			fn_buf_size = (llvm_buf_size_fn)dlsym(llvm, "LLVMGetBufferSize");
			fn_buf_dispose = (llvm_buf_dispose_fn)dlsym(llvm, "LLVMDisposeMemoryBuffer");
			ogl_init_fn fn_init = (ogl_init_fn)dlsym(glvm, "oglCodeGenServiceInitialize");
			fn_gen_ir = (ogl_gen_ir_fn)dlsym(glvm, "oglCodeGenServiceGenerateIR");
			if (fn_init && fn_gen_ir && fn_ctx_create && fn_write_bc && fn_buf_start && fn_buf_size && fn_buf_dispose && fn_mod_dispose && fn_ctx_dispose) {
				fn_init();
				loaded = 1;
				HM_ONCE("GLESIR -> AIR bridge ready (libGLVMPlugin + libLLVM)\n");
			} else {
				loaded = -1;
			}
		} else {
			loaded = -1;
		}
	}
	NSData *air = nil;
	if (loaded == 1) {
		void *ctx = fn_ctx_create();
		if (ctx != NULL) {
			void *mod = fn_gen_ir(ctx, [own bytes], [own length]);
			if (mod != NULL) {
				void *optimized = hm_gles_promote(glesLLVM, mod);
				for (int attempt = optimized ? 0 : 1; attempt < 2 && !air; ++attempt) {
					void *mb = fn_write_bc(attempt ? mod : optimized);
					if (mb != NULL) {
						const uint8_t *p = (const uint8_t *)fn_buf_start(mb);
						size_t sz = fn_buf_size(mb);
						if (p != NULL && sz >= 20 && p[0] == 0xde && p[1] == 0xc0 && p[2] == 0x17 && p[3] == 0x0b) {
							uint32_t off = 0, bc_sz = 0;
							memcpy(&off, p + 8, 4);
							memcpy(&bc_sz, p + 12, 4);
							if (off >= 20 && (size_t)off + (size_t)bc_sz <= sz && bc_sz >= 4 &&
							    p[off] == 'B' && p[off + 1] == 'C' && p[off + 2] == 0xc0 && p[off + 3] == 0xde) {
								p += off;
								sz = bc_sz;
							}
						}
						if (p != NULL && sz >= 4 && p[0] == 0x42 && p[1] == 0x43 && p[2] == 0xc0 && p[3] == 0xde) {
							air = [NSData dataWithBytes:p length:sz];
						}
						fn_buf_dispose(mb);
					}
				}
				if (optimized) fn_mod_dispose(optimized);
				fn_mod_dispose(mod);
			}
			fn_ctx_dispose(ctx);
		}
	}
	pthread_mutex_unlock(&glesir_mu);
	if (air != nil) {
		objc_setAssociatedObject(function, &kGlesirAirKey, air, OBJC_ASSOCIATION_RETAIN);
		return air;
	}
	return own;
}
